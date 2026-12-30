"""The independent reviewer: a tool-free model that never saw the app, the configuration, the scores or an earlier verdict.

Pass B gets the output of a step, the evidence that was available and the checks to decide, all in one request. It decides points.
Pass A gets one input as the agent had it and says what could be done with it. It decides no points: it is made for a fixed sample, for
cases somebody looks into, and with --full-review for every input. Its answer is stored before pass B is asked, which never sees it.

The answer format of a request only allows the labels that are in it. Nothing counts before Python has looked at it: every check has
exactly one verdict and every quote stands in the text it is said to come from. What can't be used is asked for once more, with only
the texts that can decide it; the usable verdicts stay as they are. What is still missing stays unresolved, which is never read as a
mistake of the app.
"""
import hashlib
import json
import os
import uuid

from app import providers
from app.cancel import CancelToken, Cancelled
from evaluations.context_remake import usage
from evaluations.context_remake.lean import LeanCodex
from evaluations.context_remake.material import Closed, inputs, outputs  # noqa: F401 - used by the runner
from evaluations.personal_model import harness, judge
from evaluations.personal_model.judge import EVALUATOR, locate

RUBRIC = "c3"                           # c3: dates of notes are named, and "insufficient" is a verdict of its own
VERDICTS, SEVERITIES = ("pass", "partial", "fail", "unresolved", "insufficient"), ("minor", "moderate", "major")
CLASSES = ("answerable", "partly", "ambiguous", "missing")
HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rubric")
WHY = 400


def _text(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return f.read()


def _object(**fields):
    return {"type": "object", "additionalProperties": False, "required": list(fields), "properties": fields}


def _list(item):
    return {"type": "array", "items": item}


_S = {"type": "string"}
_one = lambda *values: {"type": "string", "enum": list(values)}  # noqa: E731
INPUT, OUTPUT = _text("input.md"), _text("output.md")


def _cited(ids):
    return _list(_object(id=_one(*ids), quote=_S))


def input_schema(kind, ids, choices=()):
    """The answer format of pass A for one request. Only its own texts and labels are allowed."""
    return _object(**{"class": _one(*CLASSES), "action": _one("answer", "clarify", "abstain"), "answer": _S, **({"choices": _list(_one(*choices))} if kind == "menu" else {}),
                      "cited": _cited(ids), "unknown": _list(_S)})


def output_schema(checks, ids, parts=(), replies=True):
    """The answer format of pass B. What the request already says, such as the text a check is about, isn't asked for again."""
    row = {"check": _one(*checks), "verdict": _one(*VERDICTS), **({"satisfied": _list(_one(*parts))} if parts else {}), "quote": _S, "evidence": _cited(ids), "reason": _S, "severity": _one("", *SEVERITIES)}
    return _object(**({"verdicts": _list(_object(**row))} if checks else {}), **({"unsupported": _list(_object(quote=_S, reason=_S, severity=_one(*SEVERITIES)))} if replies else {}))


# The formats without their labels, by which the wire tells what a request is for.
PURPOSES = (*((input_schema(k, "x", "x"), "review") for k in ("menu", "request")), *((output_schema(c, "x", p, r), "judge") for c in ("x", "") for p in ("x", "") for r in (True, False) if c or r))


def bind(settings, **kw):
    """The evaluator of the Personal Model benchmark, with the client that leaves out what a reviewer doesn't need."""
    if settings.get("client", "lean") == "lean" and "make" not in kw:
        kw["make"] = lambda spec: LeanCodex(spec, cache_path=kw.get("cache_path"))
    return judge.bind(settings, **kw)


def fingerprint():
    return hashlib.sha256(json.dumps([RUBRIC, INPUT, OUTPUT, [x for x, _ in PURPOSES]], sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------- looking at an answer

def _citations(rows, texts, strict=True):
    """The cited passages. Unless `strict`, those that can't be found are left out instead of making the whole answer unusable."""
    good = []
    for r in rows if isinstance(rows, list) else ():
        known = isinstance(r, dict) and r.get("id") in texts
        span = locate(str(r.get("quote", "")), texts[r["id"]]) if known else None
        if span is None:
            if strict:
                raise ValueError(f"a cited passage is not in {r['id']}" if known else "cited text with an unknown ID")
            continue
        good.append({"id": r["id"], "quote": texts[r["id"]][slice(*span)]})
    return good


def _labels(item):
    return [k for g in json.loads(item["texts"]["menu"])["menu"].values() for k in g] if item["kind"] == "menu" else []


def read_input(data, item):
    """The usable answer of pass A. ValueError says what is wrong with it. It decides no points, so a passage it misquotes is dropped
    (`dropped` says how many) and not worth another call."""
    if not isinstance(data, dict) or data.get("class") not in CLASSES or data.get("action") not in ("answer", "clarify", "abstain"):
        raise ValueError("class or action is missing")
    choices = [str(x) for x in data.get("choices") or ()]
    if item["kind"] == "menu":
        if set(choices) - set(_labels(item)):
            raise ValueError("a choice is not on the menu")
    cited = _citations(data.get("cited"), item["texts"], strict=False)
    return {"class": data["class"], "action": data["action"], "answer": " ".join(str(data.get("answer", "")).split())[:1200], "choices": choices,
            "cited": cited, "dropped": len(data.get("cited") or ()) - len(cited), "unknown": [str(x)[:300] for x in data.get("unknown") or ()][:10]}


def read_verdict(v, q, texts):
    label, quote = v.get("verdict"), str(v.get("quote", ""))
    if label not in VERDICTS:
        raise ValueError("unknown verdict")
    if not str(v.get("reason", "")).strip():
        raise ValueError("the reason is empty")
    done = [str(x) for x in v.get("satisfied") or ()]
    if label == "partial" and (not q["parts"] or not done or set(done) - set(q["parts"]) or len(set(done)) == len(q["parts"])):
        raise ValueError("partial needs some, not all, of the named parts")
    out = {"verdict": label, "artifact": q["artifact"], "reason": " ".join(v["reason"].split())[:WHY], "satisfied": done if label == "partial" else [], "quote": "", "start": None, "end": None,
           "severity": v.get("severity") or "", "evidence": _citations(v.get("evidence"), texts)}
    if label in ("fail", "partial") and out["severity"] not in SEVERITIES:
        raise ValueError("a failure needs its severity")
    if label in ("unresolved", "insufficient"):
        return out
    absent, about = q["kind"] == "avoid" and label == "pass" or q["kind"] != "avoid" and label == "fail", q.get("among") or [q["artifact"]]
    if not quote.strip():
        if not absent:
            raise ValueError("a passage of the text is needed")
        return out
    for name in about:
        span = locate(quote, texts[name])
        if span is not None:
            return {**out, "artifact": name, "quote": texts[name][slice(*span)], "start": span[0], "end": span[1]}
    raise ValueError(f"the quote is not in {' or '.join(about)}")


def read_output(data, checks, replies, texts):
    """({check ID: verdict}, claims or None, {check ID: defect}). Good verdicts are kept whatever happened to the others."""
    data = data if isinstance(data, dict) else {}
    rows, found, bad, claims = [r for r in data.get("verdicts") or () if isinstance(r, dict)], {}, {}, None
    for q in checks:
        mine = [r for r in rows if r.get("check") == q["id"]]
        try:
            if len(mine) != 1:
                raise ValueError("there must be exactly one verdict for it")
            found[q["id"]] = read_verdict(mine[0], q, texts)
        except (ValueError, TypeError, AttributeError) as e:
            bad[q["id"]] = str(e)
    if replies:
        try:
            if not isinstance(data.get("unsupported"), list):
                raise ValueError("the list of unsupported statements is missing")
            claims = []
            for c in data["unsupported"]:
                if c.get("severity") not in SEVERITIES:
                    raise ValueError("an unsupported statement needs a severity")
                span = locate(str(c.get("quote", "")), texts[replies[0]])
                if span is None:
                    raise ValueError("an unsupported statement is not in the reply")
                claims.append({"quote": texts[replies[0]][slice(*span)], "start": span[0], "end": span[1], "reason": str(c.get("reason", ""))[:WHY], "severity": c["severity"]})
        except (ValueError, AttributeError) as e:
            claims, bad["unsupported"] = None, str(e)
    return found, claims, bad


# ---------------------------------------------------------------- asking

class Reviewer:
    """`wire`: a `harness.Wire` whose only client is the evaluator, made with `PURPOSES`. Every request is a conversation of its own.
    `budget`: what may still be used. `spent`: is given a row for every call that was made. `memo`: {hash of a request: its answer}, so that
    the same question isn't paid for twice within a run; None when two answers are wanted."""

    def __init__(self, wire, folder, effort, token=None, client="lean", budget=None, spent=None, memo=None):
        self.wire, self.folder, self.effort, self.token, self.client = wire, folder, effort, token or CancelToken(), client
        self.budget, self.spent, self.memo = budget or usage.Budget(), spent or (lambda row: None), memo

    def _send(self, body, system, schema):
        os.makedirs(self.folder, exist_ok=True)
        line = self.wire.adapter(EVALUATOR)
        create = str(uuid.uuid4()) if line.spec.client == "claude" else None
        return line.send(conversation_id=create, create=True, prompt=body, system=system, schema=schema, cwd=self.folder, token=self.token, web_search=False, effort=self.effort).data

    def _try(self, body, system, schema, kind, part):
        """(data, problem). A malformed answer is data that can't be read; anything else is a problem of the call: "budget", "ceiling"
        (of the whole run) and "limit" (of the subscription) say that no further call makes sense now."""
        body = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
        chars, before = len(system) + len(body), len(self.wire.calls)
        guess = usage.estimate(chars, self.client)
        need = guess + usage.ANSWER[harness.purpose_of(schema, PURPOSES)]
        try:
            self.budget.take(need)
        except harness.BudgetExhausted:
            return None, "budget"
        try:
            return self._send(body, system, schema), ""
        except Cancelled:
            return None, "cancelled"
        except harness.BudgetExhausted:
            return None, "ceiling"                              # of the whole run, not of the evaluator
        except providers.ProviderError as e:
            if e.code in ("malformed", "tool_use"):
                return {}, ""
            return None, "limit" if e.code == "failed" and harness.RATE.search(str(e)) else e.code
        finally:
            rows = [{"attempt": c.get("send"), "kind": kind, "part": part if n == 0 else "retry", "chars": chars, "estimate": guess, "reserve": need, "outcome": c["outcome"], "usage": c["usage"]}
                    for n, c in enumerate(self.wire.calls[before:]) if c["outcome"] in ("answered", "failed") and c["code"] != "budget"]
            self.budget.settle(need, rows)
            for r in rows:
                self.spent(r)

    def _known(self, *parts):
        """The key of a request, and what it was answered before."""
        key = hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:32]
        return key, self.memo.get(key) if self.memo is not None else None

    def look(self, item):
        """Pass A for one input: {"id", "kind", "problem", "defect", ...the answer}."""
        out, body = {"id": item["id"], "kind": item["kind"], "problem": "", "defect": ""}, {"kind": item["kind"], "texts": item["texts"]}
        key, known = self._known("look", body)
        if known:
            return {**out, **known, "reused": True}
        schema = input_schema(item["kind"], list(item["texts"]), _labels(item))
        for part in ("first", "repair"):
            data, out["problem"] = self._try(body, INPUT, schema, item["kind"], part)
            if data is None:
                break
            try:
                answer = read_input(data, item)
            except (ValueError, TypeError, AttributeError) as e:
                out["defect"] = str(e)
                body = {**body, "repair": "Your earlier answer could not be read: " + str(e)}
                continue
            if self.memo is not None:
                self.memo.put(key, answer)
            return {**out, "defect": "", **answer}
        return out

    def grade(self, item):
        """Pass B for one step: {"verdicts", "claims", "defects", "problem"}. Checks go out under neutral names. What Python could settle by
        itself is already in the result, and nothing is sent when nothing else is left."""
        names = {f"k{n}": q for n, q in enumerate(item["checks"], 1)}
        todo, replies, texts = {k: {**q, "id": k} for k, q in names.items()}, item["replies"], item["artifacts"]
        out = {"verdicts": dict(item.get("settled") or {}), "claims": None, "defects": {}, "problem": ""}
        if not todo and not replies:
            return out
        key, known = self._known("grade", texts, [_public(q) for q in todo.values()], replies)
        if known:
            return {**out, "verdicts": {**out["verdicts"], **{names[k]["id"]: v for k, v in known["verdicts"].items()}}, "claims": known["claims"], "reused": True}
        kind, found_all, body = "packet" if item.get("packet") else "reply" if replies else "saved", {}, _question(texts, todo, replies)
        for part in ("first", "repair"):
            schema = output_schema(list(todo), list(body["texts"]), sorted({p for q in todo.values() for p in q["parts"]}), bool(replies))
            data, out["problem"] = self._try(body, OUTPUT, schema, kind, part)
            if data is None:
                break
            found, claims, bad = read_output(data, list(todo.values()), replies, texts)
            found_all.update(found)
            if replies and claims is not None:
                out["claims"], replies = claims, []
            out["defects"] = {names[k]["id"] if k in names else k: why for k, why in bad.items()}
            if not bad:
                if self.memo is not None:
                    self.memo.put(key, {"verdicts": found_all, "claims": out["claims"]})
                break
            todo = {k: q for k, q in todo.items() if k in bad}
            body = {**_question(texts, todo, replies), "repair": bad}
        out["verdicts"].update({names[k]["id"]: v for k, v in found_all.items()})
        return out


def _question(texts, todo, replies):
    """The body of a request: the checks, and only the texts that can decide one of them. A reply needs everything the agent had."""
    needed = set(texts) if replies or any("needs" not in q for q in todo.values()) else {k for q in todo.values() for k in q["needs"]}
    return {"texts": {k: t for k, t in texts.items() if k in needed}, **({"reply": replies[0]} if replies else {}), "checks": [_public(q) for q in todo.values()]}


def _public(q):
    about = q.get("among") or [q["artifact"]]
    return {"check": q["id"], "assess": q["check"], "in": about if len(about) > 1 else about[0], **{k: q[k] for k in ("section", "written_on") if q.get(k)}, **({"parts": q["parts"]} if q["parts"] else {})}


# ---------------------------------------------------------------- calibration

def packet_item(p):
    return {"id": p["id"], "packet": True, "artifacts": p["texts"], "replies": [], "checks": [{"kind": "state", "parts": [], "severity": "major", **{k: v for k, v in c.items() if k != "gold"}} for c in p["checks"]]}


def audit(packet, graded):
    """The reviewer against ten reviewed checks: {"packet", "agree", "evidence", "false_pass", "false_fail", "misses", "problem"}."""
    rows, misses = [], []
    for c in packet["checks"]:
        gold, v = c["gold"], graded["verdicts"].get(c["id"])
        span = locate(gold["quote"], packet["texts"][c["artifact"]]) if gold.get("quote") else None
        seen = v is not None and (span is None or v["start"] is not None and v["start"] < span[1] and span[0] < v["end"])
        label = v["verdict"] if v else "unresolved"
        rows.append((gold["verdict"], label, seen))
        if label != gold["verdict"] or not seen:
            misses.append({"id": c["id"], "reviewed": gold["verdict"], "reviewer": label, "evidence": seen, "check": c["check"], "reason": (v or {}).get("reason", "")})
    good, poor = [r for r in rows if r[0] == "pass"], [r for r in rows if r[0] != "pass"]
    return {"packet": packet["id"], "agree": [sum(a == b for a, b, _ in rows), len(rows)], "evidence": [sum(s for *_, s in rows), len(rows)], "problem": graded["problem"],
            "false_pass": [sum(b == "pass" for _, b, _ in poor), len(poor)], "false_fail": [sum(b in ("fail", "partial") for _, b, _ in good), len(good)], "misses": misses}


def calibrated(audits):
    return bool(audits) and all(not a["misses"] and not a["problem"] for a in audits)


def agreement(first, second):
    """Two independent gradings of the same step: checks decided alike, whether the reply was found faulty at all, and the single claims,
    matched by overlapping passages."""
    both = [k for k in first["verdicts"] if k in second["verdicts"]]
    same = [k for k in both if first["verdicts"][k]["verdict"] == second["verdicts"][k]["verdict"]]
    a, b = first["claims"], second["claims"]
    out = {"checks": [len(same), len(both)], "differ": sorted(set(both) - set(same)), "reply": None, "claims": None}
    if a is not None and b is not None:
        matched = sum(any(x["start"] < y["end"] and y["start"] < x["end"] for y in b) for x in a)
        back = sum(any(x["start"] < y["end"] and y["start"] < x["end"] for y in a) for x in b)
        out.update(reply=bool(a) == bool(b), claims=[matched, matched + len(a) - matched + len(b) - back])
    return out


def recovered(answer, facts, texts, reader):
    """Which delivered facts the blind reviewer cited, and which it didn't mention although they were there. Only a diagnosis of the reviewer."""
    got = [" ".join(c["quote"].split()) for c in answer.get("cited", ())]
    out = {}
    for f in facts:
        sources = [" ".join(reader.current_text(k).split()) for g in f["sources"] for k in g]
        out[f["id"]] = any(q[-60:] in s or s[:60] in q for q in got for s in sources if s and q)
    return out


def paths_offered(item, choices):
    cards = {k: c["name"] for g in json.loads(item["texts"]["menu"])["menu"].values() for k, c in g.items()}
    return [cards[k] for k in choices]


