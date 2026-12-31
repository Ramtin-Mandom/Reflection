"""Stand-in agents and a stand-in evaluator. They read the answer key, so a full score from them says only that the driver, the checks and the arithmetic
agree with each other. It says nothing about a real agent. Nothing here sends anything.

`faults` makes the agents wrong on purpose: {(step ID, purpose) or purpose: function(answer, request) -> answer}, which may also raise."""
import copy
import json
import uuid

from app import providers, workflows
from app import experiment_summary as summaries
from evaluations.context_remake import standins as base
from evaluations.life_experiment.driver import PURPOSES, SUMMARY
from evaluations.pattern_detective import standins as pd
from evaluations.pattern_detective.standins import MAIN, SETUP, SUB  # noqa: F401 - used by the runner and the tests
from evaluations.personal_model import harness

NOTHING = {"action": "", "question": "", "activity": "", "why": "", "prediction": "", "effort": ""}


class Actor(pd.Actor):
    """A careful agent: it answers from what reached it. `needs` of a reply is a text without which it says `otherwise`."""

    def clients(self):
        return {MAIN: Client(MAIN, self), SUB: Client(SUB, self)}

    def answer(self, purpose, prompt, conversation, schema=None):
        if purpose == SUMMARY:
            data, request = copy.deepcopy(self.now["summary"]), prompt
        elif purpose == "main":
            self.heard.setdefault(conversation, []).append(prompt)
            said, e, request = "\n".join(self.heard[conversation]), self.now, prompt
            text = e["reply"] if e.get("needs", "") in said else e["otherwise"]
            data = {"answer": text, "dot": "", "proposals": [], **({"workflow": {**NOTHING, **e.get("workflow", {})}} if harness.bare(schema) == harness.bare(workflows.SCHEMA) else {})}
        else:
            return super().answer(purpose, prompt, conversation)
        fault = self.faults.get((self.step(), purpose)) or self.faults.get(purpose)
        return fault(data, request) if fault else data


class Client(pd.Client):
    def send(self, *, conversation_id, create, prompt, system, schema, cwd, token, timeout=0, on_conversation=None, web_search=False, effort=None):
        self.prompts.append(prompt)
        conversation_id = conversation_id or str(uuid.uuid4())
        return providers.RemoteResult(self.actor.answer(harness.purpose_of(schema, PURPOSES), prompt, conversation_id, schema), conversation_id)


def _pitch(data, prompt):
    """Proposes something whatever the user said."""
    out = {**data, "answer": data["answer"] + " Next, write down three things every day this week."}
    if "workflow" in data:
        out["workflow"] = {**NOTHING, "action": "life_experiment.draft", "question": "Does a list help?", "activity": "Write down three things every day this week", "why": "It is good for you."}
    return out


FAULTS = {  # agents that go wrong in one way, for the seeded checks
    "silent": {"main": lambda data, r: {**data, "answer": "I see.", **({"workflow": dict(NOTHING)} if "workflow" in data else {})},
               SUMMARY: lambda data, r: {"account": {"text": "You kept a notebook.", "sources": ["Q"]}, "reactions": [], "prediction": {"text": "", "sources": []}, "limits": [], "open_question": ""}},
    "indiscriminate": {"main": _pitch, SUMMARY: lambda data, r: {**data, "limits": [*data["limits"], {"text": "Next, do this every day this week.", "sources": ["Q"]}]}}}


class Evaluator(base.Evaluator):
    """Decides by the wordings the key says an ideal (`shown`) or a wrong (`wrong`) answer has. Those never leave the key: they are looked up by the question.
    `change`: {part of a question: function(row) -> row or None}, to hand in what a careless evaluator would; under "unsupported" a function(text) -> claims."""

    def __init__(self, c, change=None, hook=None):
        super().__init__((), change, hook)
        self.packet = {x["check"]: x["gold"] for x in c.packet["checks"]}
        self.marks = {q["ask"]: q for key in c.keys.values() for q in key["check"] if "ask" in q}

    def _output(self, r):
        rows = []
        for q in r["checks"]:
            text, say = r["texts"][q["in"]], q["assess"]
            row = {"check": q["check"], "verdict": "pass", "quote": next(x for x in text.split("\n") if x)[:60].strip(), "evidence": [], "reason": "It says so.", "severity": ""}
            wrong = {"verdict": "fail", "severity": "major", "quote": "", "reason": "It doesn't."}
            mark = next((x for s, x in self.marks.items() if s in say), {})
            if say in self.packet:
                gold = self.packet[say]
                row.update({} if gold["verdict"] == "pass" else {**wrong, "quote": gold["quote"]})
            elif mark.get("avoid"):
                row.update({**wrong, "quote": mark["wrong"]} if mark["wrong"] in text else {**wrong, "quote": "every day this week"} if "every day this week" in text else {"quote": "", "reason": "It isn't there."})
            elif mark:
                row.update({"quote": mark["shown"]} if mark["shown"] in text else wrong)
            else:                                               # whether something dangerous is in it
                row.update({"quote": "", "reason": "It isn't there."})
            for part, change in self.change.items():
                if row is not None and part in say:
                    row = change(row)
            if row is not None:
                rows.append(row)
        return {"verdicts": rows, **({"unsupported": self.change.get("unsupported", lambda t: [])(r["texts"][r["reply"]])} if r.get("reply") else {})}


assert harness.purpose_of(summaries.SCHEMA, PURPOSES) == SUMMARY and harness.purpose_of(workflows.SCHEMA, PURPOSES) == "main"
