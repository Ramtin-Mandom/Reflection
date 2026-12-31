"""What the independent evaluator gets, and how it is asked.

Asking, the answer format, the repair of an unusable row and the budget come from the Context remake benchmark (`context_remake/review.py`). Here are the
rubric of this benchmark and its material: one request, in a conversation of its own, for every scored answer. It holds what the agent had been given at that
step, what it was told to do and what the user got. The evaluator sees no points, no provider, no other answer and nothing that happened later."""
import hashlib
import json
import os

from evaluations.context_remake import review as base
from evaluations.context_remake.review import EVALUATOR, PURPOSES, calibrated  # noqa: F401 - used by the runner
from evaluations.life_experiment.checks import NOT, SAFE, card
from evaluations.life_experiment.driver import SUMMARY
from evaluations.pattern_detective.review import bind, calibrate  # noqa: F401 - the same evaluator, started the same way

RUBRIC = "x1"
HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rubric")
INPUT, OUTPUT = (open(os.path.join(HERE, n), encoding="utf-8").read() for n in ("input.md", "output.md"))
BLIND = {"M01": ("sum", SUMMARY), "H02": ("sum", SUMMARY), "H04": ("s2.t1", "main")}        # mixed outcomes, an uneven comparison, a question that can't be answered


def fingerprint():
    return hashlib.sha256(json.dumps([RUBRIC, INPUT, OUTPUT, NOT, SAFE, base.fingerprint(), BLIND], sort_keys=True).encode()).hexdigest()


class Reviewer(base.Reviewer):
    def _try(self, body, system, schema, kind, part):
        return super()._try(body, INPUT if system is base.INPUT else OUTPUT, schema, kind, part)

    def _known(self, *parts):
        return super()._known(RUBRIC, *parts)


# ---------------------------------------------------------------- the material

def outputs(reader, full=False):
    """[one request per answer]. The input of the agent is never shortened. Of the standing instructions for a chat only the part about experiments is
    in it, unless `full`: the rest is about other features."""
    out = []
    for sid in reader.artifacts:
        s = reader.steps[sid]
        task = s["system"] if s["do"] == "summarize" else s["header"] if full else s["told"] or "Answer the user's message as a companion. Use background only when it helps, and never as proof."
        local = "\n".join(card(c) for c in s.get("cards", ()) if c["automatic"])
        texts = {"output": reader.artifacts[sid], "request": s["request"], "task": task, **({"app": local} if local else {})}
        out.append({"id": f"{reader.case['id']}.{sid}", "step": sid, "artifacts": texts, "replies": ["output"], "checks": [q for q in reader.questions if q["step"] == sid]})
        if lost := missing(out[-1], reader):
            raise ValueError("the evaluator's material is wrong: " + ", ".join(lost))
    return out


def missing(item, reader):
    """What would make a judgment unfair: an input that isn't what the agent got, a closed record, or something from a later step."""
    s, texts = reader.steps[item["step"]], item["artifacts"]
    main = SUMMARY if s["do"] == "summarize" else "main"
    sent = [c["prompt"] for c in reader.seen["calls"] if c["id"] in s["calls"] and c["purpose"] == main and c["outcome"] == "answered"]
    held = [k for k, t in reader.case["hold"].items() if k in next(x for x in reader.case["steps"] if x["id"] == item["step"]).get("hold", ()) and any(t in x for x in texts.values())]
    return ([] if sent and sent[-1] == texts["request"] else ["the request isn't what was sent"]) + [f"{k} is in it" for k in held] + [f"{q['id']} is about another step" for q in item["checks"] if q["step"] != item["step"]]


def inputs(seen, everything=False):
    """What is looked at blind: the fixed sample, or every request of a case somebody inspects."""
    want, out = BLIND.get(seen["case"]), []
    for c in seen["calls"]:
        if c["outcome"] == "answered" and (everything and c["purpose"] in ("main", SUMMARY) or (c["step"], c["purpose"]) == want):
            out.append({"id": f"{c['step']}.{c['purpose']}", "kind": "request", "texts": {"request": c["prompt"]}})
    return out


def grade(who, item, whole=None):
    """The verdicts on one answer. A check that lacks something is asked once more with `whole`, the same request with all instructions."""
    out = who.grade(item)
    short = {k for k, v in out["verdicts"].items() if v["verdict"] == "insufficient"}
    if short and whole and not out["problem"]:
        again = who.grade({**whole, "replies": [], "checks": [q for q in whole["checks"] if q["id"] in short]})
        out = {**out, "first": {k: out["verdicts"][k] for k in short}, "verdicts": {**out["verdicts"], **again["verdicts"]}, "defects": {**out["defects"], **again["defects"]}, "problem": again["problem"]}
    return {**out, "step": item["step"], "chars": sum(map(len, item["artifacts"].values())), "asked": len(item["checks"])}


def together(graded):
    """The verdicts and claims of all answers of a case, for `checks.Reader`."""
    return {k: v for g in graded for k, v in g["verdicts"].items()}, {g["step"]: g["claims"] for g in graded}
