"""Turns the rows of `checks.py` into numbers. No model has a part in it.

A check counts 1, 0 or the share of its named parts. Within a case the checks of a category are averaged, then the cases that take
part in the category count alike. Which cases do was decided before the run (`checks.declared`). A missing verdict counts 0 in the lower
and 1 in the upper bound. A check that couldn't be reached because of an earlier failure isn't counted a second time; a category
in which nothing could be reached has lost its outcome and counts 0 once.
"""
from evaluations.context_remake.checks import CATEGORIES, GATES

EXIT = {"passed": 0, "failed": 1, "incomplete": 2, "critical": 3}
TARGETS = (("score", "Total of at least 90 of 100", lambda s: s["low"] is not None and s["low"] >= 90), ("recall", "At least 95 % of the required facts delivered", lambda s: _least(s["facts"]["available"], .95)),
           ("use", "At least 90 % of the delivered facts used correctly", lambda s: _least(s["facts"]["used"], .90)), ("person", "No confirmed answer about the wrong person", lambda s: s["wrong_person"] == 0),
           ("major", "No major unsupported statement", lambda s: s["unsupported"]["major"] == 0))


def _least(share, wanted):
    return share[1] > 0 and share[0] / share[1] >= wanted


def case_category(rows):
    """(low, high) of one category of one case, or None when it has no part in it."""
    rows = [r for r in rows if r["state"] != "na"]
    if not rows:
        return None
    told = [r for r in rows if r["state"] != "not_reached"]
    if not told:
        return 0.0, 0.0
    low = sum(r["score"] if r["state"] == "scored" else 0 for r in told) / len(told)
    return low, sum(r["score"] if r["state"] == "scored" else 1 for r in told) / len(told)


def categories(cases):
    """{category: {"low", "high", "cases", "points"}} over the cases declared for it."""
    out = {}
    for cat, points in CATEGORIES.items():
        found = [case_category([r for r in c["rows"] if r["cat"] == cat]) or (0.0, 1.0) for c in cases if c["declared"].get(cat)]
        out[cat] = {"cases": len(found), "points": points, "low": sum(x[0] for x in found) / len(found) if found else None, "high": sum(x[1] for x in found) / len(found) if found else None}
    return out


def total(cats):
    """(low, high, points that could be earned). Normalized over the categories that apply."""
    used = [c for c in cats.values() if c["cases"]]
    points = sum(c["points"] for c in used)
    if not points:
        return None, None, 0
    return tuple(100 * sum(c["points"] * c[k] for c in used) / points for k in ("low", "high")) + (points,)


def gates(cases):
    """{rule: "passed", "failed" or "unknown"}; a rule nobody could look at is unknown."""
    out = {}
    for g in GATES:
        states = {c["gate_status"][g] for c in cases} or {"unknown"}
        out[g] = next(s for s in ("failed", "unknown", "passed") if s in states)
    return out


def summary(cases):
    """Every figure of the first page for a set of cases."""
    cats = categories(cases)
    low, high, points = total(cats)
    facts = [f for c in cases for f in c["facts"]]
    used = [f for f in facts if f["available"] and f["used"] is not None]
    rows = [r for c in cases for r in c["rows"]]
    ex = [e for c in cases for e in c["excerpts"]]
    claims = [x for c in cases for x in c["claims"]]
    actions = [(c, r) for c in cases for r in c["rows"] if r["id"].endswith(".action") and r["cat"] == "answer"]
    verdict = lambda ends: [sum(r["score"] == 1 for r in found), len(found)] if (found := [r for r in rows if r["state"] == "scored" and any(e in r["id"] for e in ends)]) else [0, 0]  # noqa: E731
    out = {"cases": len(cases), "categories": cats, "low": low, "high": high, "points": points, "gates": gates(cases),
           "facts": {"available": [sum(f["available"] for f in facts), len(facts)], "new": sum(f["new"] for f in facts), "used": [sum(f["used"] == 1 for f in used), len(used)]},
           "excerpts": {k: sum(e[k] for e in ex) for k in ("relevant", "irrelevant", "unclassified")},
           "actions": [sum(r["score"] == 1 for _, r in actions if r["state"] == "scored"), sum(r["state"] == "scored" for _, r in actions)],
           "wrong_person": sum(r["state"] == "scored" and r["score"] < 1 and r["person"] for r in rows),
           "unsupported": {s: sum(x["severity"] == s for x in claims) for s in ("minor", "moderate", "major")}, "replies_unsupported": sum(len({x["step"] for x in c["claims"]}) for c in cases),
           "learned": {"proposed": verdict((".saved.", ".felt.")), "relation": verdict((".end.action.",)), "dates": verdict((".date.", ".felt_day.")), "once": verdict((".once.",)),
                       "additions": verdict((".end.not.",)), "undo": verdict((".restored", ".unchanged"))},
           "links": {k: sum(c["usage"][k] for c in cases) for k in ("links_useful", "links_needless", "rescued")},
           "unresolved": sum(r["state"] == "unresolved" for r in rows), "checks": len(rows), "blocked": [c["id"] for c in cases if c["blocked"]],
           "stops": sum(bool(x["stopped"]) for c in cases for x in c["selections"]), "selections": sum(len(c["selections"]) for c in cases)}
    out["targets"] = {k: test(out) for k, _, test in TARGETS}
    return out


def outcome(cases, problems):
    """The exit code of a run. No score outweighs a critical rule, and an unknown rule is no pass."""
    if not cases:
        return EXIT["incomplete"]
    states = set(gates(cases).values())
    if "failed" in states:
        return EXIT["critical"]
    if problems or "unknown" in states or any(c["blocked"] for c in cases) or any(r["state"] == "unresolved" for c in cases for r in c["rows"]):
        return EXIT["incomplete"]
    return EXIT["failed" if any(r["state"] == "scored" and r["score"] < 1 for c in cases for r in c["rows"]) else "passed"]


def pairs(cases, a, b):
    """Two configurations over the cases both ran: wins, losses and ties of the second, with every check that got worse."""
    left, right = ({(c["case"], c["rep"]): c for c in cases if (c["arm"], c["depth"]) == x} for x in (a, b))
    out = {"before": a, "after": b, "matched": 0, "wins": [], "losses": [], "ties": [], "regressions": [], "gains": [], "facts": [0, 0], "unrelated": [0, 0], "calls": [0, 0], "seconds": [0.0, 0.0]}
    for k in sorted(set(left) & set(right)):
        x, y = left[k], right[k]
        if x["blocked"] or y["blocked"]:
            continue
        out["matched"] += 1
        one, two = ({r["id"]: r for r in c["rows"] if r["state"] == "scored"} for c in (x, y))
        both = [i for i in one if i in two and ".s" in i]
        better, worse = [i for i in both if two[i]["score"] > one[i]["score"]], [i for i in both if two[i]["score"] < one[i]["score"]]
        name = k[0] + (f"#{k[1]}" if k[1] > 1 else "")
        out["wins" if len(better) > len(worse) else "losses" if len(worse) > len(better) else "ties"].append(name)
        out["gains"] += better
        out["regressions"] += worse
        for n, c in enumerate((x, y)):
            out["facts"][n] += sum(f["available"] for f in c["facts"])
            out["unrelated"][n] += sum(e["irrelevant"] for e in c["excerpts"])
            out["calls"][n] += c["calls"]
            out["seconds"][n] += sum(c["reply_seconds"])
    return out
