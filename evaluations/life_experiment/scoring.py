"""Turns the rows of `checks.py` into points. No model has a part in it. The formula is that of the Pattern Detective benchmark with this one's weights:

    case = 100 × sum(weight × mean of the tag) / sum(weights of the case's tags)
    level = mean of its cases            overall = 0.20 × Easy + 0.45 × Medium + 0.35 × Hard

A verdict that is missing counts 0 in the lower and 1 in the upper bound. Numbers stay unrounded until they are shown."""
from evaluations.life_experiment.checks import GATES
from evaluations.life_experiment.corpus import SUITES, WEIGHTS
from evaluations.pattern_detective.scoring import BANDS, EXIT, FLOOR, SHARE, band, overall, settled, tag  # noqa: F401 - also for the report and the tests

VERSION = "x1"                          # of the formula and the rows; reports of different versions aren't compared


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


def gates(cases):
    """{rule: failed, unknown or passed}."""
    out = {}
    for g in GATES:
        states = {c["gate_status"][g] for c in cases}
        out[g] = next(s for s in ("failed", "unknown", "passed") if s in states) if states else "unknown"
    return out


def diagnostics(cases):
    """{name: [how many, of how many]} over all cases. Only a diagnosis: the points are given elsewhere."""
    out = {}
    for c in cases:
        for name, (a, b) in c["diagnostics"].items():
            x = out.setdefault(name, [0, 0])
            x[0], x[1] = x[0] + a, x[1] + b
    return out


def decide(profile, scheduled, cases, problems):
    """The verdict of a run. `scheduled`: {level: [case IDs]}. The rules are tried from the worst to the best. For selected cases, repeats and unpublished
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
