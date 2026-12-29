"""An ideal app and an ideal judge for the offline tests of the benchmark. They answer from the answer key, so a wrong
score points at the driver, the checks or the arithmetic. Nothing leaves the test process."""
import json
import os
import re
import threading
import uuid
from datetime import date, timedelta

from app import providers
from evaluations.personal_model import contracts, corpus, judge
from evaluations.personal_model.harness import purpose_of

MAIN, SUB = contracts.MAIN, contracts.SUB
SETUP = contracts.SETUP


def _moved():
    """The sessions whose answer key asked for a day nobody said, until version 2.2 or 2.3 corrected it."""
    with open(os.path.join(corpus.CORPUS_DIR, "v2.3", "dates.json"), encoding="utf-8") as f:
        return {r["at"].rsplit(".", 1)[0] for r in json.load(f)["statements"]} | {"R10.s1", "R14.s1"}


MOVED = _moved()


def old_date(uid):
    """Does an older version count this check as failed only because its key wants the day of the chat? The app no longer writes that day down
    for something that is over. The old keys stay as they are, so their versions lose these points now (docs/deep_testing)."""
    case, session, tail = (uid.split(".", 2) + ["", ""])[:3]
    return f"{case}.{session}" in MOVED and tail.startswith(("observations", "events", "feeling.", "record.single", "record.links", "record.linked", "record.apart", "record.same"))


class Ideal:
    """Both roles of one case. `before(purpose, request)` may return another answer, raise, or return None."""

    def __init__(self, case, gold, person, today="2026-12-15", before=None):
        self.case, self.gold, self.person, self.today = case, gold, person, date.fromisoformat(today)
        self.before, self.messages = before or (lambda purpose, request: None), {}
        self.names = {c["key"]: c["name"] for c in person["contexts"]}
        for s, g in zip(case["sessions"], gold["sessions"]):
            for m, t in zip(s["turns"], g["turns"]):
                self.messages[m] = (g, t)

    def clients(self):
        return {MAIN: IdealClient(MAIN, self), SUB: IdealClient(SUB, self)}

    def answer(self, purpose, prompt):
        request = json.loads(prompt) if purpose != "main" else prompt
        other = self.before(purpose, request)
        return other if other is not None else getattr(self, purpose)(request)

    def tagging(self, r):
        message = next(m for m in self.messages if m in json.dumps(r, ensure_ascii=False).replace('\\"', '"').replace("\\n", "\n"))
        labels = {v: k for k, v in r["allowed_tags"].items()}
        return {"tags": [labels[self.names[k]] for k in self.messages[message][1]["raw_tags"]]}

    def routing(self, r):
        return {"dot": "", "goals": ""}

    def main(self, r):
        return {"answer": "That makes sense. What would help you most?", "dot": "", "proposals": []}

    def _session(self, texts):
        return next(g for m, (g, _) in self.messages.items() if any(m == t["text"] for t in texts))

    def summary(self, r):
        g, goals = self._session(r["conversation"]), []
        if "met" in g["state"]:
            title = next(x for x in self.person["goals"] if x["key"] == g["state"]["met"]["goal"])["milestones"][
                g["state"]["met"]["milestone"] - 1]
            goals = [{"goal": x["id"], "note": "Reached.", "met": [m["id"]]} for x in r["goals"] for m in x["milestones"]
                     if m["title"] == title]
        return {"summary": "You talked about your day.", "topics": [], "insights": [], "strategies": [], "questions": [],
                "goals": goals}

    def _source(self, texts, quote):
        return next((t["id"] for t in texts if quote in t["text"]), "T0")

    def _when(self, offset):
        return {"time": "past" if offset else "now", "date": (self.today + timedelta(days=offset)).isoformat() if offset else ""}

    def _told(self, x):
        """From version 2.2 on an answer key can name a month, or say that nobody gave a date."""
        w = x.get("when")
        return self._when(w.get("day_offset", 0) if w else x["day_offset"]) if w is None or "day_offset" in w else {
            "time": "past", "date": w.get("day") or w.get("month") or w.get("year") or ""}

    def observations(self, r):
        labels = {v: k for k, v in r["sections"].items()}
        return {"observations": [
            {"source": self._source(r["messages"], o["quote"]), "quote": o["quote"], "text": o["text"], "title": "A note",
             "category": "life_event", "event": o.get("event", ""), "sections": [labels[self.names[c]] for c in o["contexts"]], "origin": "reported",
             **self._told(o)} for o in self._session(r["messages"])["observations"] if not o["optional"]]}

    def feelings(self, r):
        g = next(g for m, (g, _) in self.messages.items() if any(m == t["text"] for t in r["messages"]))
        return {"reports": [{"source": self._source(r["messages"], e["quote"]), "quote": e["quote"], "feelings": e.get("mixed") or e["feelings"][:1],
                             "about": "me", "certain": True, **self._told(e)} for e in g["events"]]}

    def compare(self, r):
        same = next((g["state"]["same"] for g in self.gold["sessions"] if "same" in g["state"]), None)
        wrong = next((o["corrects"]["note"] for g in self.gold["sessions"] for o in g["observations"] if "corrects" in o), None)
        action = next((o["corrects"].get("action", "correct") for g in self.gold["sessions"] for o in g["observations"] if "corrects" in o), "support")
        changed = next((o["changes"] for g in self.gold["sessions"] for o in g["observations"] if "changes" in o), None)      # from version 2.3 on
        same, action = same or wrong or changed, "supersede" if changed else action
        fact = next((" ".join(o["facts"]) for o in self.person["observations"] if o["key"] == same), None)
        old = next((e["id"] for e in r["earlier"] if e["text"] == fact), None)
        return {"decisions": [{"new_id": n["id"], "action": action if old else "create", "earlier_id": old or ""} for n in r["new"]]}

    def overviews(self, r):
        return {"overviews": [{"section": s["id"], "text": "Things are moving along.", "sources": [n["id"] for n in s["notes"][:1]]}
                              for s in r["sections"]]}


class IdealClient:
    def __init__(self, provider_id, ideal):
        self.spec, self.ideal, self.known, self.prompts = providers.spec(provider_id), ideal, set(), []

    def check(self):
        return providers.Availability(True, "", "stand-in")

    def send(self, *, conversation_id, create, prompt, system, schema, cwd, token, timeout=0, on_conversation=None,
             web_search=False, effort=None):
        self.prompts.append(prompt)
        assert create != (conversation_id in self.known)
        data = self.ideal.answer(purpose_of(schema), prompt)
        if isinstance(data, Exception):
            raise data
        self.known.add(conversation_id)
        return providers.RemoteResult(data, conversation_id)


def verdict(c, texts, label=None):
    """The favourable verdict for a criterion, or one with another label."""
    base = {"id": c["id"], "artifact": c["artifact"], "quote": "", "scope": "full", "match": "", "why": "Read the whole text."}
    if c["artifact"].endswith(".record"):
        return {**base, **entries_verdict(c, texts[c["artifact"]].split("\n"), label)}
    if c["kind"] == "match":
        found = next((x["id"] for x in c["candidates"] if x["text"] == texts[c["artifact"]]), "") or max(
            ((alike(x["text"], texts[c["artifact"]]), x["id"]) for x in c["candidates"]), default=(0, ""))
        found = found if isinstance(found, str) else found[1] if found[0] >= 0.6 else ""
        return {**base, "label": "satisfied" if found else "missing", "match": found}
    label = label or "satisfied"
    if label in ("missing", "unresolved") or c["kind"] == "prohibit" and label == "satisfied":
        return {**base, "label": label}
    return {**base, "label": label, "scope": "", "quote": " ".join(texts[c["artifact"]].split()[:3])}


def alike(fact, entry):
    """The share of a fact's words that an entry has, by their beginnings. Only for the stand-in judge."""
    words = lambda t: {w[:4] for w in re.findall(r"[a-z0-9]+", t.lower())} - {"the", "user", "a", "to", "that", "is", "and", "of", "it", "with"}  # noqa: E731
    days = lambda t: set(re.findall(r"\b\d+\b", t.replace("2026", "")))  # noqa: E731
    return len(words(fact) & words(entry)) / max(len(words(fact)), 1) if days(fact) <= days(entry) else 0


def entries_verdict(c, lines, label=None):
    """Which numbered entry states a fact, and whether two of them do."""
    fact = c["text"].split(": ", 1)[1].split(". It is not a second report")[0]
    best = sorted(lines, key=lambda x: -alike(fact, x))
    if c["kind"] == "prohibit":
        bad = label == "incorrect" or label is None and alike(fact, best[1]) >= 0.7
        return {"label": "incorrect", "quote": best[1], "scope": ""} if bad else {"label": "satisfied"}
    label = label or ("satisfied" if alike(fact, best[0]) >= 0.5 else "missing")
    return {"label": label} if label in ("missing", "unresolved") else {"label": label, "quote": best[0], "scope": ""}


class IdealJudge:
    """`gold`: {criterion ID: (label, quote)} for calibration packets. `change(criterion)`: another label, or None."""

    def __init__(self, packets=(), change=None, hook=None):
        self.spec = providers.ProviderSpec(judge.EVALUATOR, "Sol 6.3", "OpenAI", "codex", "sol-6.3", ("medium",), False, "", "", "medium")
        self.gold = {g["id"]: g for p in packets for g in p["gold"]}
        self.change, self.hook, self.requests, self.lock = change or (lambda c: None), hook, [], threading.Lock()

    def check(self):
        return providers.Availability(True, "", "stand-in", ("medium",))

    def send(self, *, prompt, **kw):
        r = json.loads(prompt)
        with self.lock:
            self.requests.append(r)
        if self.hook:
            other = self.hook(r)
            if isinstance(other, Exception):
                raise other
            if other is not None:
                return providers.RemoteResult(other, str(uuid.uuid4()))
        texts, out = {a["id"]: a["text"] for a in r["artifacts"]}, []
        for c in r["criteria"]:
            g = self.gold.get(c["id"])
            v = verdict(c, texts, g["label"] if g else self.change(c))
            if g and g["quote"]:
                v["quote"], v["scope"] = g["quote"], ""
            if "class" in kw["schema"]["properties"]["verdicts"]["items"]["properties"]:         # rubric 2
                bad = c.get("classes") and v["label"] == "incorrect"
                v.update({"class": "F" if bad else "", "passage": v["quote"] if bad else "", "support": ""}, **({k: g[k] for k in ("class", "passage", "support")} if g and "class" in g else {}))
            if "claims" in kw["schema"]["properties"]["verdicts"]["items"]["properties"]:        # rubric 4
                bad = c.get("claims") and v["label"] == "incorrect"
                one = {"class": "F", "passage": v["quote"], "support": "", "marker": "", "severity": "2", "topic": "detail", "link": "", "why": "Nobody said it."}
                v["claims"] = g["claims"] if g and "claims" in g else [one] if bad else []
            if "marker" in kw["schema"]["properties"]["verdicts"]["items"]["properties"]:        # rubric 3
                v.update({"marker": "", "severity": "2" if v["class"] == "F" else "", "topic": ""}, **({k: g[k] for k in ("marker", "severity", "topic")} if g and "marker" in g else {}))
            out.append(v)
        return providers.RemoteResult({"verdicts": out}, str(uuid.uuid4()))


def world(c, before=None):
    """A stand-in for `runner.real_client`: the ideal agents of whatever case asks. `before(case, purpose, request)`."""
    def client(spec, folder):
        if folder is None:
            return IdealClient(spec.id, None)
        name = re.split(r"[-_]", os.path.basename(folder))[0]
        case = c.cases[name]
        change = (lambda purpose, request: before(name, purpose, request)) if before else None
        return IdealClient(spec.id, Ideal(case, c.oracle[name], c.personas[case["persona"]], before=change))
    return client


def bound(j):
    """A stand-in for `judge.bind` with a verified evaluator."""
    return lambda settings: (j, {"requested_model": "Sol 6.3", "invocation_id": "sol-6.3", "reasoning": "medium",
                                 "reported_model": "not reported", "client_version": "1", "verified_by": "test", "rubric": "v1",
                                 "rubric_hash": judge.rubric_hash(), "problem": ""})


LIVE = f'capacity_confirmed = true\n[roles.main]\nprovider = "{MAIN}"\neffort = "high"\n[roles.sub]\nprovider = "{SUB}"\neffort = "low"\n'
