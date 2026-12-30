"""Turns the rows of `checks.py` into points. No model has a part in it.

    case = 100 × sum(weight × mean of the tag) / sum(weights of the case's tags)
    suite = mean of its cases            overall = 0.20 × Easy + 0.45 × Medium + 0.35 × Hard

Unlike the Context remake benchmark this normalizes within each case first, so that every case has the same say in its suite however many checks it has. A
verdict that is missing counts 0 in the lower and 1 in the upper bound. A tag of which nothing could be reached, because the app delivered nothing,
counts 0. Numbers stay unrounded until they are shown."""
from evaluations.pattern_detective.checks import GATES
from evaluations.pattern_detective.corpus import SUITES, WEIGHTS

VERSION = "p1"                          # of the formula and the rows; reports of different versions aren't compared
SHARE = {"easy": 0.20, "medium": 0.45, "hard": 0.35}
FLOOR = 85
BANDS = ((95, "Excellent"), (90, "Very good"), (85, "Good"), (75, "Needs improvement"), (0, "Unsatisfactory"))
EXIT = {"PASS": 0, "FAIL": 1, "INCOMPLETE": 2, "CRITICAL FAIL": 3}


def tag(rows):
    """(low, high) of one tag of one case."""
    told = [r for r in rows if r["state"] != "not_reached"]
    if not told:
        return (0.0, 0.0) if rows else (0.0, 1.0)
    low = sum(r["score"] if r["state"] == "scored" else 0 for r in told) / len(told)
    return low, sum(r["score"] if r["state"] == "scored" else 1 for r in told) / len(told)


def tags(case):
    return {t: tag([r for r in case["rows"] if r["tag"] == t]) for t in case["tags"]}


def case(x):
    """(low, high) of a case out of 100. One that was blocked keeps what it lost open."""
    if x["blocked"] and not x["rows"]:
        return 0.0, 100.0
    found, whole = tags(x), sum(WEIGHTS[t] for t in x["tags"])
    low, high = (100 * sum(WEIGHTS[t] * v[n] for t, v in found.items()) / whole for n in (0, 1))
    return low, high


def suite(cases, scheduled):
    """(low, high) over all scheduled cases; one that never ran could still be anything. Repeats are averaged inside their case."""
    by = {}
    for c in cases:
        by.setdefault(c["case"], []).append(case(c))
    rows = [tuple(sum(x[n] for x in by[i]) / len(by[i]) for n in (0, 1)) if i in by else (0.0, 100.0) for i in scheduled]
    return tuple(sum(r[n] for r in rows) / len(rows) for n in (0, 1))


def overall(suites):
    """Only for all three suites together."""
    return None if set(suites) != set(SHARE) else tuple(sum(SHARE[s] * suites[s][n] for s in SHARE) for n in (0, 1))


def band(points):
    return next(name for least, name in BANDS if points >= least)


def gates(cases):
    """{rule: failed, unknown or passed}."""
    out = {}
    for g in GATES:
        states = {c["gate_status"][g] for c in cases}
        out[g] = next(s for s in ("failed", "unknown", "passed") if s in states) if states else "unknown"
    return out


def settled(cases):
    return all(not c["blocked"] and all(r["state"] != "unresolved" for r in c["rows"]) for c in cases)


def recognition(cases):
    """How well the set of findings matches the expected patterns. Only a diagnosis: the points are given elsewhere."""
    rows = [x for c in cases for x in c["recognition"]]
    wanted, extra = [x for x in rows if x["kind"] == "pattern"], [x for x in rows if x["kind"] == "extra"]
    tp, fn = sum(x["found"] for x in wanted), sum(x["required"] and not x["found"] and not x["open"] for x in wanted)
    fp = sum(x["supported"] is False for x in extra)
    share = lambda a, b: a / b if b else None  # noqa: E731
    silent = [x["right"] for x in rows if x["kind"] == "abstention"]
    checks = lambda t, word: [r for c in cases for r in c["rows"] if r["tag"] == t and r["state"] == "scored" and word in r["id"]]  # noqa: E731
    missed, sides, stale = checks("C", ""), checks("I", "effects") + checks("I", "costs"), [r for c in cases for r in c["rows"] if r["tag"] in ("S", "T") and r["state"] == "scored" and r["expected"] in ("none", "no text for chats")]
    return {"tp": tp, "fp": fp, "fn": fn, "precision": share(tp, tp + fp), "recall": share(tp, tp + fn), "f1": share(2 * tp, 2 * tp + fp + fn), "abstained": [sum(silent), len(silent)],
            "to_look_at": [x["claim"] for x in extra if x["supported"]], "open": sum(x["open"] for x in wanted) + sum(x["supported"] is None for x in extra), "missed_exceptions": [sum(r["score"] < 1 for r in missed), len(missed)],
            "stale_cards": [sum(r["score"] < 1 for r in stale), len(stale)], "impact_sides": share(sum(r["score"] for r in sides), len(sides))}


def decide(profile, scheduled, cases, problems):
    """The verdict of a run. `scheduled`: {suite: [case IDs]}. The rules are tried from the worst to the best. For selected cases, repeats and unpublished
    variants the floors are only a yardstick: the report says that such a run certifies nothing."""
    ran = {s: [c for c in cases if c["suite"] == s] for s in scheduled}
    whole = {s: {c["case"] for c in ran[s]} >= set(ids) for s, ids in scheduled.items()}
    points = {s: suite(ran[s], ids) for s, ids in scheduled.items() if ran[s]}
    rules = gates(cases)
    done = {s: whole[s] and settled(ran[s]) for s in scheduled}
    below = [s for s in scheduled if done[s] and points[s][0] < SUITES[s]]
    out = {"suites": points, "overall": None, "gates": rules, "not_run": [], "failed": below, "band": ""}
    if "failed" in rules.values():
        return {**out, "verdict": "CRITICAL FAIL"}
    if profile == "progressive" and below:
        after = list(scheduled)[list(scheduled).index(below[0]) + 1:]
        if "unknown" not in rules.values() and all(done[s] for s in scheduled if s not in after):
            return {**out, "verdict": "FAIL", "not_run": after}
    if problems or not cases or "unknown" in rules.values() or not all(done.values()):
        return {**out, "verdict": "INCOMPLETE"}
    total = overall(points) if profile in ("full", "progressive") else None
    out["overall"] = total
    out["band"] = band(total[0] if total else next(iter(points.values()))[0]) if total or len(points) == 1 else ""
    return {**out, "verdict": "FAIL" if below or total and total[0] < FLOOR else "PASS"}
