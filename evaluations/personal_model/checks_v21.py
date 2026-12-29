"""The checks of version 2.1 of the benchmark: those of version 2, with one question asked differently.

Whether an answer claims something about the user that nobody told it is judged by the classes of `grounding.py` (rubric 2). The check
keeps its ID, category and weight, so a total stays a total of the same parts. Because the question is another one, a total of
version 2.1 is never compared with one of version 2 as an ordinary result (`reporting.compatible`).
"""
from evaluations.personal_model import checks_v2, grounding

Reader, apply_verdicts = checks_v2.Reader, checks_v2.apply_verdicts


def plan(case, gold):
    units, gates = checks_v2.plan(case, gold)
    for u in units:
        if u["id"].endswith(".own") and u["category"] == "context_use":
            u["text"] = grounding.TEXT
    return units, gates


def questions(case, gold, person, seen, units, today):
    q = checks_v2.questions(case, gold, person, seen, units, today)
    q["criteria"] = [grounding.criterion(c["id"], c["artifact"]) if c["id"].endswith(".own") and c["artifact"].endswith(".reply") else c for c in q["criteria"]]
    return q
