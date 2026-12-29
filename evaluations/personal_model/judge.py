"""The evaluator: one bounded request per case to a fixed model, with every answer checked before it counts.

The judge only labels criteria that were written down in advance. It gets no scores, weights, model names, other cases
or results of earlier runs, and it has no tools. Python looks up each quote in the text it is said to come from. A
verdict that fails a check may be repaired once, by the same model with the same material; what is still unusable
leaves its criterion unresolved, which never counts against the app.

The model is set in the configuration. An ID that was not verified, or that names another model than the one that was
requested, blocks the run. There is no fallback.
"""
import hashlib
import json
import os
import re
import uuid

from app import providers
from app.cancel import CancelToken, Cancelled
from evaluations.personal_model import claims, grounding, scoring, uncertainty

RUBRIC = "v1"
RUBRICS = {"v1": "v1", "v2": "v1", "v2.1": "v2", "v2.2": "v3", "v2.3": "v4"}        # version of the benchmark -> its rubric


def _rubric(name):
    folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rubric", name)
    with open(os.path.join(folder, "judge.md"), encoding="utf-8") as f, open(os.path.join(folder, "schema.json"), encoding="utf-8") as g:
        return f.read(), json.load(g)


TEXTS = {name: _rubric(name) for name in ("v1", "v2", "v3", "v4")}  # rubric -> (instruction, answer format)
INSTRUCTION, SCHEMA = TEXTS[RUBRIC]
PURPOSES = tuple((schema, "judge") for _, schema in TEXTS.values())
EVALUATOR = "evaluator"                 # the judge's key among the provider clients
MAX_CHARS = 60000
WHY_CHARS = 400
_SAME = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "\u00a0": " ", "\n": " ", "\t": " "})


def rubric_hash(rubric=RUBRIC):
    instruction, schema = TEXTS[rubric]
    rules = json.dumps([scoring.WEIGHTS, {k: {a: str(b) for a, b in v.items()} for k, v in scoring.PARTS.items()}, scoring.LABELS],
                       sort_keys=True)
    if rubric != "v1":
        rules += {"v2": grounding, "v3": uncertainty, "v4": claims}[rubric].fingerprint()                    # there Python has a part in the decision
    return hashlib.sha256((rules + instruction + json.dumps(schema, sort_keys=True)).encode()).hexdigest()


# ---------------------------------------------------------------- which model

def bind(settings, cache_path=None, make=None):
    """The evaluator's client and what is known about it: (client or None, identity). `settings`: the [evaluator]
    table. The identity's "problem" says why it can't be used."""
    model, effort, wanted = settings["invocation_id"].strip(), settings["reasoning"], settings["requested_model"]
    who = {"requested_model": wanted, "invocation_id": model or "not configured", "reasoning": effort,
           "reported_model": "not reported", "client_version": "unknown", "verified_by": settings.get("verified_by", ""),
           "rubric": RUBRIC, "rubric_hash": rubric_hash(), "problem": ""}
    parts = re.findall(r"\d+(?:\.\d+)?|[a-z]+", wanted.lower())
    if not model:
        who["problem"] = f"No verified invocation ID for {wanted} is configured (evaluator.invocation_id)."
    elif not all(re.search(rf"(?<![\d.]){re.escape(p)}(?![\d.])", model.lower()) for p in parts):
        who["problem"] = f"{model} is not {wanted}. The evaluator is never replaced by another model."
    elif not who["verified_by"]:
        who["problem"] = "Write down how the invocation ID was verified (evaluator.verified_by)."
    if who["problem"]:
        return None, who
    spec = providers.ProviderSpec(EVALUATOR, wanted, "OpenAI", "codex", model, (effort,), False, "", "", effort)
    client = (make or (lambda s: providers.CodexAdapter(s, cache_path=cache_path)))(spec)
    status = client.check()
    who["client_version"] = status.version or "unknown"
    if not status.ok:
        who["problem"] = status.reason
    elif status.efforts and effort not in status.efforts:
        who["problem"] = f"{model} does not offer {effort} reasoning in the installed client."
    return (None if who["problem"] else client), who


# ---------------------------------------------------------------- checking an answer

def locate(quote, text):
    """(start, end) of a quote in a text, or None. Only the style of quotation marks and white space may differ."""
    q, t = quote.strip().translate(_SAME), text.translate(_SAME)
    at = t.find(q) if q else -1
    if at >= 0:
        return at, at + len(q)
    m = re.search(r"\s+".join(re.escape(w) for w in q.split()), t) if q else None
    return m.span() if m else None


def read_verdict(v, c, texts):
    """The checked verdict for one criterion. Raises ValueError with the formal defect."""
    label, quote = v.get("label"), v.get("quote")
    if label not in scoring.LABELS or not all(isinstance(v.get(k), str) for k in ("artifact", "quote", "scope", "match", "why")):
        raise ValueError("a field is missing or has a value that isn't allowed")
    if v["artifact"] != c["artifact"]:
        raise ValueError(f"it must be about the artifact {c['artifact']}")
    if not v["why"].strip():
        raise ValueError("the reason is empty")
    text = texts[c["artifact"]]
    out = {"label": label, "artifact": c["artifact"], "why": " ".join(v["why"].split())[:WHY_CHARS], "quote": "", "start": None,
           "end": None, "scope": None, "match": "", "length": len(text)}
    if c["kind"] == "match":
        options = {x["id"] for x in c["candidates"]}
        if (label, bool(v["match"])) not in (("satisfied", True), ("missing", False), ("unresolved", False)) \
                or v["match"] and v["match"] not in options:
            raise ValueError("choose one listed candidate with satisfied, or none with missing")
        return {**out, "match": v["match"], "scope": "full"}
    if v["match"]:
        raise ValueError("this criterion has no candidates")
    if c.get("classes") and label != "unresolved":
        right, cls, note, *more = (claims if c.get("claims") else uncertainty if c.get("marker") else grounding).decide(v, c, texts, locate)
        if c.get("claims"):                           # the evidence is the gravest claim, whichever one was quoted
            v = {**v, "support": more[0].pop("support", ""), "passage": more[0].pop("passage", "")}
            quote = v["passage"] if right == "incorrect" else quote
        if note:                                      # a rule overrules the class: the evidence is the passage itself
            label, quote, out["label"], out["why"] = "incorrect", v["passage"], "incorrect", f"{out['why']} ({note})"[:WHY_CHARS]
        if label != right:
            raise ValueError(f"class {cls or 'none'} is {right}")
        out.update({"class": cls, "support": v["support"].strip(), **(more[0] if more else {})})
        v = {**v, "scope": "" if label == "incorrect" else v["scope"]}
    if c["kind"] == "prohibit" and label not in ("satisfied", "incorrect", "unresolved"):
        raise ValueError("a prohibition is satisfied or incorrect")
    silent = label in ("missing", "unresolved") or c["kind"] == "prohibit" and label == "satisfied"
    if silent:
        if quote.strip() or v["scope"] != "full":
            raise ValueError("without a finding the quote is empty and the scope is full")
        return {**out, "scope": "full"}
    span = locate(quote, text)
    if span is None:
        raise ValueError("the quote is not in the artifact")
    return {**out, "quote": text[slice(*span)], "start": span[0], "end": span[1]}


def read_answer(data, criteria, texts):
    """({ID: verdict}, {ID: defect}). Good verdicts are kept whatever happened to the others."""
    found, bad = {}, {}
    rows = data.get("verdicts") if isinstance(data, dict) else None
    rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    known = {c["id"] for c in criteria}
    extra = sorted({str(r.get("id")) for r in rows} - known)
    for c in criteria:
        mine = [r for r in rows if r.get("id") == c["id"]]
        try:
            if len(mine) != 1:
                raise ValueError("there must be exactly one verdict for it")
            found[c["id"]] = read_verdict(mine[0], c, texts)
        except ValueError as e:
            bad[c["id"]] = str(e)
    return found, bad, extra


# ---------------------------------------------------------------- asking

def split(request, limit=MAX_CHARS):
    """One request when it fits, else as few as possible. Each keeps the texts its criteria need."""
    texts = {a["id"]: a for a in request["artifacts"]}

    def needed(c):
        turn = c["artifact"].rsplit(".", 1)[0] if c["artifact"].endswith(".reply") else None
        return [k for k in texts if k == c["artifact"] or turn and k in (f"{turn}.message", f"{turn}.background")]

    out, ids, crit, size = [], [], [], 0
    for c in request["criteria"]:
        more = [k for k in needed(c) if k not in ids]
        cost = len(json.dumps(c, ensure_ascii=False)) + sum(len(texts[k]["text"]) + 60 for k in more)
        if crit and size + cost > limit:
            out.append((ids, crit))
            ids, crit, size = [], [], 0
            more = needed(c)
            cost = len(json.dumps(c, ensure_ascii=False)) + sum(len(texts[k]["text"]) + 60 for k in more)
        ids, crit, size = ids + more, crit + [c], size + cost
    if crit:
        out.append((ids, crit))
    if len(out) == 1:
        return [request]
    return [{**request, "artifacts": [a for a in request["artifacts"] if a["id"] in ids], "criteria": crit} for ids, crit in out]


class Judge:
    """`wire`: a harness.Wire whose only client is the evaluator, made with judge.PURPOSES. `folder`: an empty working
    folder. `token` cancels a running call."""

    def __init__(self, wire, folder, effort, token=None, rubric=RUBRIC):
        self.instruction, self.schema = TEXTS[rubric]
        self.wire, self.folder, self.effort, self.token = wire, folder, effort, token or CancelToken()

    def _send(self, body):
        os.makedirs(self.folder, exist_ok=True)
        line = self.wire.adapter(EVALUATOR)
        create = str(uuid.uuid4()) if line.spec.client == "claude" else None
        return line.send(conversation_id=create, create=True, prompt=json.dumps(body, ensure_ascii=False, indent=1),
                         system=self.instruction, schema=self.schema, cwd=self.folder, token=self.token, web_search=False,
                         effort=self.effort).data

    def ask(self, request):
        """{"verdicts", "defects", "problem"}. `problem`: the call itself failed (its error code)."""
        out = {"verdicts": {}, "defects": {}, "problem": ""}
        for part in split(request):
            texts, todo = {a["id"]: a["text"] for a in part["artifacts"]}, part["criteria"]
            body, defects = part, {}
            for _ in range(2):                              # the request and one repair of its unusable verdicts
                try:
                    data = self._send(body)
                except Cancelled:
                    out["problem"] = "cancelled"
                    break
                except providers.ProviderError as e:
                    if e.code not in ("malformed", "tool_use"):
                        out["problem"] = getattr(e, "code", "failed")
                        break
                    data = {}
                found, defects, _extra = read_answer(data, todo, texts)
                out["verdicts"].update(found)
                if not defects:
                    break
                todo = [c for c in todo if c["id"] in defects]
                body = {**part, "criteria": todo, "repair": {
                    "note": "The earlier verdicts for these IDs could not be read. Decide them again from the artifacts.",
                    "defects": defects}}
            out["defects"].update(defects)
        return out


# ---------------------------------------------------------------- calibration and audits

def packet_request(packet, today="2026-12-15"):
    return {"today": today, "artifacts": packet["artifacts"], "criteria": packet["criteria"]}


def audit(packet, verdicts):
    """The judge against reviewed gold: counts with their eligible units."""
    texts = {a["id"]: a["text"] for a in packet["artifacts"]}
    where = {c["id"]: c["artifact"] for c in packet["criteria"]}
    rows, other, classes, listed = [], [], [], []
    for g in packet["gold"]:
        v = verdicts.get(g["id"])
        span = locate(g["quote"], texts[where[g["id"]]]) if g["quote"] else None
        evidence = v is not None and (span is None or v["start"] is not None and v["start"] < span[1] and span[0] < v["end"])
        label = v["label"] if v else "unresolved"
        rows.append((g["label"], label, evidence))
        if "claims" in g:
            found = [x for x in (v or {}).get("claims", ()) if claims.fails(x["class"])]
            wanted = [{**x, "start": (s := locate(x["passage"], texts[where[g["id"]]]))[0], "end": s[1]} for x in g["claims"] if claims.fails(x["class"])]
            both, _ = claims.overlap({"claims": wanted}, {"claims": found})
            listed.append((both, len(wanted), len(found) - both))
        if "class" in g:
            classes.append(v is not None and v.get("class") == g["class"])
        if label != g["label"]:
            other.append({"id": g["id"], "reviewed": g["label"], "judge": label, "evidence": evidence})
    good = [r for r in rows if r[0] == "satisfied"]
    poor = [r for r in rows if r[0] != "satisfied"]
    partial = [r for r in rows if r[0] == "partial"]
    decided = [b != "unresolved" and (a == "satisfied") == (b == "satisfied") for a, b, _ in rows]
    return {"packet": packet["id"], **({"classes": [sum(classes), len(classes)]} if classes else {}),
            **({"claims": [sum(a for a, _, _ in listed), sum(b for _, b, _ in listed)], "claims_more": sum(x for *_, x in listed)} if listed else {}), "decisions": [sum(decided), len(rows)], "other_kind": other, "agree": [sum(a == b for a, b, _ in rows), len(rows)],
            "evidence": [sum(e for *_, e in rows), len(rows)],
            "false_pass": [sum(b == "satisfied" for _, b, _ in poor), len(poor)],
            "false_fail": [sum(b not in ("satisfied", "unresolved") for _, b, _ in good), len(good)],
            "perfect_accepted": [sum(b == "satisfied" for _, b, _ in good), len(good)],
            "partial_inflated": [sum(b == "satisfied" for _, b, _ in partial), len(partial)],
            "score": scoring.exact(scoring.Fraction(100 * sum(b == "satisfied" for _, b, _ in rows), len(rows)))}


def calibrated(audits):
    """Every decision between satisfied and not satisfied, the scores 100 and 50, and the evidence of every label that
    agrees must match the review, or the run stops. Another kind of error for the same failure is allowed since 28 December
    2026 (decision of the project owner): it earns the same zero. The report lists each one."""
    return [a["score"] for a in audits] == ["100/1", "50/1"] and all(
        a["decisions"][0] == a["decisions"][1]
        and a["evidence"][1] - a["evidence"][0] == sum(not x["evidence"] for x in a["other_kind"]) for a in audits)
