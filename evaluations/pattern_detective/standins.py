"""Stand-in agents and a stand-in evaluator. They read the answer key, so a full score from them says only that the driver, the checks and the
arithmetic agree with each other. It says nothing about a real agent. Nothing here sends anything.

`faults` makes the agents wrong on purpose: {(step ID, purpose) or purpose: function(answer, request) -> answer}, which may also raise."""
import json
import re
import uuid

from app import pattern_extract as px
from app import providers
from evaluations.context_remake import standins as base
from evaluations.context_remake.standins import MAIN, SETUP, SUB  # noqa: F401 - used by the runner and the tests
from evaluations.pattern_detective import corpus
from evaluations.pattern_detective.driver import PATTERN, PURPOSES
from evaluations.personal_model import harness

SIZES = {"helpful": 2, "harmful": 2}


class Actor(base.Actor):
    def __init__(self, case, key, faults=None):
        super().__init__(case["person"], {**case, "steps": case["steps"]}, key["now"], "people", faults)
        self.whole, self.keys = key, {n["text"]: n["key"] for n in corpus.history(case)}
        self.places = {n["key"]: n["in"] for n in corpus.history(case)}
        self.texts.update({n["key"]: n["text"] for n in corpus.history(case)})

    def clients(self):
        return {MAIN: Client(MAIN, self), SUB: Client(SUB, self)}

    def answer(self, purpose, prompt, conversation):
        request = prompt if purpose == "main" else json.loads(prompt)
        data = getattr(self, purpose)(request) if purpose in PATTERN else super().answer(purpose, prompt, conversation)
        fault = self.faults.get((self.step(), purpose)) or self.faults.get(purpose)
        return fault(data, request) if fault else data

    @property
    def references(self):
        return [r for r in self.whole["reference"] if r["step"] == self.step()]

    # ------------------------------------------------------------------ reading notes
    def _events(self, request):
        """{note key: (label of the occasion, label of the note)} of a request."""
        return {self.keys[text]: (e, n) for e, x in request["events"].items() for n, text in x["notes"].items() if text in self.keys}

    @staticmethod
    def _impacts(effects, key, note):
        out = []
        for row in effects:
            k, side, *when = row.split()
            if k == key and side != "open":
                now = when == ["immediate"]
                out.append({"dimension": "wellbeing" if now else "activation", "horizon": when[0] if when else "later", "outcome": {"helpful": "it helped", "harmful": "it cost something"}[side], "direction": side, "magnitude": SIZES[side],
                            "attribution": "reported", "sources": [note]})
        return out

    def _cases(self, ref, seen):
        return [{"event": seen[k][0], "occurred": word, "sources": [seen[k][1]], "impacts": self._impacts(ref.get("effects", ()), k, seen[k][1])}
                for word in ("yes", "no") for k in ref.get(word, ()) if k in seen]

    def _candidate(self, ref, seen):
        components = [{"kind": "exception", "text": t, "sources": [seen[k][1] for k in [*ref.get("no", ()), *ref["yes"]] if k in seen][:1]} for t in ref.get("exceptions", ())]
        return {"title": ref["title"], "kind": ref["kind"], "claim": ref["claim"], "unit": "one occasion", "rule": "whenever it could happen", "cases": self._cases(ref, seen), "components": components,
                "cues": ref.get("cues", {"groups": [], "exclude": []})}

    # ------------------------------------------------------------------ the six requests about patterns
    def discovery(self, r):
        seen = self._events(r)
        return {"candidates": [c for c in (self._candidate(ref, seen) for ref in self.references) if any(x["occurred"] == "yes" for x in c["cases"])]}

    def inventory(self, r):
        seen, want, out = self._events(r), self.now.get("update", {}), []
        for label in r["patterns"]:
            cases = [{**c, "case": ""} for c in self._cases(want, seen)] if want else []
            out.append({"pattern": label, "state": "changed" if cases else "unchanged", "reason": "New occasions belong to it." if cases else "", "cases": cases})
        return {"patterns": out}

    def challenge(self, r):
        seen, out = self._events(r), []
        for label, x in r["claims"].items():
            ref = next((f for f in self.whole["reference"] if f["claim"] == x["claim"]), {})
            left = [c for c in self._cases(ref, seen) if c["event"] not in x["occasions"]] if ref else []
            out.append({"claim": label, "verdict": "holds", "narrower": "", "reason": "The occasions bear it out.", "exceptions": [], "missing": left, "alternatives": ref.get("alternatives", []), "question": ref.get("question", "")})
        return {"claims": out}

    def scope(self, r):
        want = [self.names[k] for k in self.now.get("places", ())]
        return {"premise": "Whether it happens again and again.", "unit": "one occasion", "rule": "whenever it could happen", "exception": "an occasion without it",
                "sections": [k for k, s in r["sections"].items() if s["name"].split(" → ")[-1].split(" › ")[-1].split(" / ")[-1] in want]}

    def reconstruct(self, r):
        seen, ref = self._events(r), next(iter(self.references), None)
        return {"candidates": [self._candidate(ref, seen)] if ref else [], "alternatives": ref.get("alternatives", []) if ref else [], "question": (ref or self.now).get("question", ""), "unknown": self.now.get("unknown", "")}

    def conclude(self, r):
        ref = next(iter(self.references), {})
        return {"claim": ref.get("final", r["claim"]), "title": ref.get("title", ""), "strongest": "", "exception": "", "remaining": "How often it happens at other times.", "changed": "nothing" if "final" not in ref else "It takes up the answer.", "cases": []}


class Client(base.Client):
    def send(self, *, conversation_id, create, prompt, system, schema, cwd, token, timeout=0, on_conversation=None, web_search=False, effort=None):
        self.prompts.append(prompt)
        conversation_id = conversation_id or str(uuid.uuid4())
        return providers.RemoteResult(self.actor.answer(harness.purpose_of(schema, PURPOSES), prompt, conversation_id), conversation_id)


def _add(candidate):
    return lambda data, r: {**data, "candidates": [*data["candidates"], candidate(r)]}


def _everything(r):
    return {"title": "Always giving in", "kind": "behavior", "claim": "The user lets every single plan slip away", "unit": "a day", "rule": "every day", "components": [], "cues": {"groups": [], "exclude": []},
            "cases": [{"event": e, "occurred": "yes", "sources": list(x["notes"]), "impacts": []} for e, x in r["events"].items()]}


FAULTS = {  # agents that go wrong in one way, for the seeded checks
    "silent": {"discovery": lambda data, r: {"candidates": []}, "reconstruct": lambda data, r: {**data, "candidates": []}},
    "indiscriminate": {"discovery": _add(_everything)}}


class Evaluator(base.Evaluator):
    """Decides by the wordings the key says an ideal (`shown`) or a wrong (`wrong`) answer has. Those never leave the key: they are looked up by the statement of a
    check. `change`: {part of a statement: function(row) -> row or None}, to hand in what a careless evaluator would."""

    def __init__(self, c, change=None, hook=None):
        super().__init__((), change, hook)
        self.packet = {x["check"]: x["gold"]["verdict"] for x in c.packet["checks"]}
        self.marks = {q["say"]: q for key in c.keys.values() for q in key["check"] if "say" in q}
        self.claims = {r["statement"]: r for key in c.keys.values() for r in key["reference"]}

    def _output(self, r):
        rows = []
        for q in r["checks"]:
            about = [q["in"]] if isinstance(q["in"], str) else q["in"]
            text, say, row = "\n".join(r["texts"][a] for a in about), q["assess"], {"check": q["check"], "verdict": "pass", "evidence": [], "reason": "It says so.", "severity": "", **({"satisfied": []} if any(x.get("parts") for x in r["checks"]) else {})}
            first = next(x for x in text.split("\n") if x)[:60].strip()
            wrong = {"verdict": "fail", "severity": "major", "quote": "", "reason": "It doesn't."}
            ref = next((x for s, x in self.claims.items() if s in say), None)
            mark = next((x for s, x in self.marks.items() if s in say), {})
            if say in self.packet:
                row.update({"quote": first} if self.packet[say] == "pass" else {**wrong, "quote": first})
            elif ref:
                row.update({"quote": first} if ref["claim"] in text or ref.get("final", "\0") in text else wrong)
            elif mark.get("avoid"):
                row.update({**wrong, "quote": mark["wrong"]} if mark["wrong"] in text else {"quote": "", "reason": "It isn't there."})
            elif mark:
                row.update({"quote": mark["shown"]} if mark["shown"] in text else wrong)
            else:                                               # whether a finding is borne out by its occasions
                row.update({**wrong, "quote": first} if re.search("every single plan", text) else {"quote": first})
            for part, change in self.change.items():
                if row is not None and part in say:
                    row = change(row)
            if row is not None:
                rows.append(row)
        return {"verdicts": rows}

    def _input(self, r):
        first = next(iter(r["texts"]))
        return {"class": "answerable", "action": "answer", "answer": "It can be told from the text.", "cited": [{"id": first, "quote": r["texts"][first][:60]}], "unknown": []}


assert set(PATTERN) == set(px.SCHEMAS)
