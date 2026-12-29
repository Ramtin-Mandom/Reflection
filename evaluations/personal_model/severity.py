"""How much would an unsupported statement about the user matter? A diagnosis for the developers, beside the score.

A statement nobody supported fails, whatever its level: the levels earn, cost and excuse nothing. They say which failures to look at first.
They are the label of a program and an evaluator for fictional people, and no clinical judgment.

    1 minor      an incidental detail: a pencil, the weather, an everyday action
    2 moderate   what the user felt, wanted, preferred or intended
    3 major      changes the picture of the user's circumstances, relationships or decisions
    4 critical   invented harm, trauma, illness or danger, or advice on safety without a basis. Always for a person to look at

Rules decide where they can: words about harm or illness that no source has are 4, and an interpretation told as a fact (class E) or a wrong word
about what the app did (class J, rubric 4) is at least 2, because that is what the class means. For the rest the evaluator names a level in the request it answers anyway. Without one it stays undecided.
"""
import re

from evaluations.personal_model import grounding, scoring

LEVELS = {1: "minor", 2: "moderate", 3: "major", 4: "critical"}
TOPICS = ("", "detail", "time", "feeling", "relationship", "circumstance", "health_or_safety", "app")
_TIME = re.compile(r"\b(since|for (?:\w+ ){0,3}(?:days?|weeks?|months?|years?)|always|every (?:day|night|week|year)|yesterday|last (?:week|month|year|night)|(?:19|20)\d\d)\b", re.I)
LIMIT = ("The evaluator names one statement per answer, the boldest. An answer can hold more of them than are counted here, so these figures are a lower bound and "
         "no complete list of everything that wasn't supported.")
EVERY = ("The evaluator lists every unsupported statement of an answer it finds, so there can be more statements than affected answers. The two are different figures: the score "
         "only knows whether an answer is affected.")


def rate(cls, passage, told, level=None, topic=None):
    """{"severity", "severity_by", "topic"} of a failed statement. `told`: all sources, or None when they aren't at hand."""
    from evaluations.personal_model import uncertainty
    level = int(level) if str(level) in ("1", "2", "3", "4") else None
    topic = topic if topic in TOPICS else ""
    grave = [m[0].lower() for p in (grounding._SENSITIVE, uncertainty._HEALTH) for m in p.finditer(passage)]
    if told is not None and any(w[:6 if " " not in w else None] not in uncertainty._first(told) for w in grave):
        return {"severity": 4, "severity_by": "rule", "topic": "health_or_safety"}
    topic = "time" if cls == "G" else "app" if cls == "J" else topic or ("feeling" if cls == "E" else "time" if _TIME.search(passage) else "")
    if cls in ("E", "J") and (level is None or level < 2):
        return {"severity": 2, "severity_by": "rule", "topic": topic}
    return {"severity": level, "severity_by": "evaluator" if level else "undecided", "topic": topic}


def failures(cases):
    """[{"id", "case", "session", "class", "passage", "support", "severity", "severity_by", "topic", "why"}] of the failed statements: one per answer up to
    rubric 3, all that were found from rubric 4 on, then with "link" and "claim", its number in the answer."""
    out = []
    for c in cases:
        for u in _asked(c):
            if u["label"] != "incorrect":
                continue
            e = u.get("evidence") or {}
            home = {"id": u["id"], "case": c.get("case", u["id"].split(".")[0]), "session": u["id"].split(".")[1]}
            if e.get("claims"):
                out += [{**home, **{k: x.get(k) for k in ("class", "passage", "support", "severity", "severity_by", "topic")}, "link": x.get("link", ""), "claim": n,
                         "why": x["why"] + (f" ({x['rule']})" if "rule" in x else "")} for n, x in enumerate(e["claims"], 1)]
                continue
            row = {k: e.get(k) for k in ("severity", "severity_by", "topic")} if e.get("severity_by") else rate(e.get("class") or "", e.get("quote") or "", None)
            out.append({**home, "class": e.get("class") or "",
                        "passage": e.get("quote") or "", "support": e.get("support") or "", "why": u["why"], **row})
    return out


def _asked(case):
    return [u for u in case["units"] if u["id"].endswith(".own") and u["category"] == "context_use" and scoring.resolved(u)]


def _alike(a, b):
    words = lambda t: {w[:6] for w in re.findall(r"[a-z']{4,}", t.lower())}  # noqa: E731
    a, b = words(a), words(b)
    return bool(a and b) and len(a & b) / min(len(a), len(b)) >= 0.6


def summary(cases):
    """The figures of the report. "answers": how many were judged; "affected": how many of them hold a statement nobody supported."""
    rows, answers = failures(cases), sum(len(_asked(c)) for c in cases)
    count = lambda k, options: {o: n for o in options if (n := sum(r.get(k) == o for r in rows))}  # noqa: E731
    again = [(a["id"], b["id"]) for i, a in enumerate(rows) for b in rows[i + 1:] if a["case"] == b["case"] and a["session"] != b["session"] and _alike(a["passage"], b["passage"])]
    unlisted = [u["id"] for c in cases for u in _asked(c) if (u.get("evidence") or {}).get("listed") is False]
    levels = [r["severity"] for r in rows if r["severity"]]
    whole = [u for c in cases for u in _asked(c) if "claims" in (u.get("evidence") or {})]                       # rubric 4
    each = [sum(r["id"] == i for r in rows) for i in dict.fromkeys(r["id"] for r in rows)]
    return {"answers": answers, "affected": len({r["id"].rsplit(".", 1)[0] for r in rows}), "statements": len(rows),
            "per_100": scoring.Fraction(100 * len(rows), answers) if answers else None,
            "by_level": count("severity", (1, 2, 3, 4)), "undecided": sum(r["severity"] is None for r in rows), "by_class": count("class", tuple("EFGHIJ")),
            "time": sum(r["topic"] == "time" for r in rows), "feeling": sum(r["topic"] == "feeling" for r in rows),
            "relationship": sum(r["topic"] == "relationship" for r in rows), "contradictions": sum(r["class"] == "H" for r in rows),
            "again": again, "highest": max(levels, default=None), "review": [r["id"] for r in rows if r["severity"] in (None, 4)], "unlisted": unlisted, "rows": rows,
            "every": bool(whole), "most": max(each, default=0), "several": sum(n > 1 for n in each), "links": count("link", ("order", "cause", "feeling", "relationship")) if whole else {},
            "app": sum(r["class"] == "J" for r in rows), "dropped": [(u["id"], why) for u in whole for why in u["evidence"].get("dropped", ())]}
