"""All arithmetic of the benchmark. Pure functions on plain data, exact fractions, no model and no clock.

A case is a list of units that is fixed before anything runs:

- check: one requirement or prohibition, with a label. Only "satisfied" earns credit, and it earns all of it.
- set:   expected against returned IDs, scored as F1.

Units start as "unresolved". Whatever could not be observed or judged stays that way and turns the score into an
interval; it is never counted as right or wrong. Means are taken in this order: check or set, group (a turn, or a
session for what End session wrote), case, person, category.
"""
from fractions import Fraction

LABELS = ("satisfied", "missing", "incorrect", "contradictory", "partial", "unresolved")
WEIGHTS = {"tags": 7, "retrieval": 12, "context_use": 12, "progressive": 8, "temporal": 10, "contradictions": 7,
           "extraction": 10, "consolidation": 7, "emotional": 10, "response": 10, "learning": 7}
NAMES = {"tags": "Tag classification", "retrieval": "Retrieval", "context_use": "Context use",
         "progressive": "Progressive activation", "temporal": "Temporal accuracy", "contradictions": "Contradictions",
         "extraction": "Extraction and summary", "consolidation": "Consolidation", "emotional": "Emotional timeline",
         "response": "Response behavior", "learning": "Cross-session learning"}
# The parts of a category inside one case. A category that isn't listed has one part.
PARTS = {"extraction": {"observations": Fraction(1, 2), "evidence": Fraction(1, 4), "summary": Fraction(1, 4)},
         "emotional": {"events": Fraction(1, 2), "checklist": Fraction(1, 2)}}
STATUSES = ("passed", "failed", "errored", "skipped")
ZERO, ONE = Fraction(0), Fraction(1)
UNKNOWN = (ZERO, ONE)


class ScoringError(ValueError):
    pass


# ---------------------------------------------------------------- units

def check(uid, category, group, part="", kind="require", text="", **more):
    return {"type": "check", "id": uid, "category": category, "group": group, "part": part, "kind": kind,
            "text": text, "label": "unresolved", "why": "not run", "evidence": None, **more}


def id_set(uid, category, group, expected, part="", **more):
    """`expected`: IDs that must be returned. An empty list declares that nothing must be returned."""
    expected = sorted(expected)
    if len(set(expected)) != len(expected):
        raise ScoringError(f"{uid} expects an ID twice")
    return {"type": "set", "id": uid, "category": category, "group": group, "part": part, "expected": expected,
            "matched": [], "extra": [], "neutral": [], "resolved": False, "why": "not run", **more}


def decide(unit, label, why="", evidence=None):
    if unit["type"] != "check" or label not in LABELS:
        raise ScoringError(f"{unit['id']}: invalid label {label!r}")
    unit.update(label=label, why=why, evidence=evidence)


def match(expected, predicted, edges):
    """The largest one-to-one matching {predicted: expected}. `edges`: predicted -> acceptable expected IDs. Ties go to
    the first ID in order, so the result doesn't depend on the order the predictions arrived in."""
    taken = {}

    def place(p, seen):
        for e in sorted(set(edges.get(p, ())) & set(expected)):
            if e not in seen:
                seen.add(e)
                if e not in taken or place(taken[e], seen):
                    taken[e] = p
                    return True
        return False

    for p in sorted(set(predicted)):
        place(p, set())
    return {p: e for e, p in taken.items()}


def fill(unit, returned, edges=None, neutral=(), why=""):
    """Records what was returned. `edges` says which expected ID a returned one stands for (itself by default).
    `neutral` ones are allowed and earn nothing."""
    returned = sorted(set(returned))
    pairs = match(unit["expected"], returned, edges if edges is not None else {r: [r] for r in returned})
    neutral = sorted(set(neutral) & set(returned) - set(pairs))
    unit.update(matched=sorted(pairs.values()), neutral=neutral, resolved=True, why=why,
                extra=[r for r in returned if r not in pairs and r not in neutral], pairs=pairs)


def ratio(unit):
    """(lowest, highest) possible credit of one unit."""
    if unit["type"] == "check":
        return UNKNOWN if unit["label"] == "unresolved" else (ONE, ONE) if unit["label"] == "satisfied" else (ZERO, ZERO)
    if not unit["resolved"]:
        return UNKNOWN
    tp, fp, fn = numbers(unit)
    value = Fraction(2 * tp, 2 * tp + fp + fn) if tp + fp + fn else ONE       # both empty, as declared
    return value, value


def numbers(unit):
    tp = len(unit["matched"])
    return tp, len(unit["extra"]), len(unit["expected"]) - tp


def precision_recall(unit):
    """(precision, recall), None where there is nothing to divide by."""
    tp, fp, fn = numbers(unit)
    return (Fraction(tp, tp + fp) if tp + fp else None), (Fraction(tp, tp + fn) if tp + fn else None)


def resolved(unit):
    return unit["label"] != "unresolved" if unit["type"] == "check" else unit["resolved"]


def right(unit):
    return ratio(unit) == (ONE, ONE)


# ---------------------------------------------------------------- means

def mean(bounds):
    bounds = list(bounds)
    if not bounds:
        raise ScoringError("a mean of nothing")
    return tuple(sum((b[i] for b in bounds), ZERO) / len(bounds) for i in (0, 1))


def _grouped(items, key):
    out = {}
    for x in items:
        out.setdefault(x[key], []).append(x)
    return out


def case_score(units, category):
    """(lowest, highest) credit of one case in one category, or None when it takes no part in it."""
    mine = [u for u in units if u["category"] == category]
    if not mine:
        return None
    parts = _grouped(mine, "part")
    weights = PARTS.get(category, {"": ONE})
    if set(parts) != set(weights):
        raise ScoringError(f"{mine[0]['id']}: {category} needs the parts {sorted(weights)}, it has {sorted(parts)}")
    total = [ZERO, ZERO]
    for name, weight in weights.items():
        # Checks of one group are a checklist (k of n); a set is a group of its own.
        value = mean(mean(ratio(u) for u in group) for group in _grouped(parts[name], "group").values())
        total = [t + weight * v for t, v in zip(total, value)]
    return tuple(total)


def case_status(case):
    if not case["started"]:
        return "skipped"
    if not all(resolved(u) for u in case["units"]) or any(g["status"] == "unknown" for g in case["gates"]):
        return "errored"
    bad = any(not right(u) for u in case["units"]) or any(g["status"] == "breach" for g in case["gates"])
    return "failed" if bad else "passed"


def score(cases):
    """The whole result of `cases` ({"id", "persona", "started", "units", "gates"}). JSON-ready apart from fractions."""
    categories = {}
    for name in WEIGHTS:
        people = {}
        for c in cases:
            value = case_score(c["units"], name)
            if value is not None:
                people.setdefault(c["persona"], {})[c["id"]] = value
        if people:
            each = {p: mean(v.values()) for p, v in people.items()}
            units = [u for c in cases for u in c["units"] if u["category"] == name]
            categories[name] = {"weight": WEIGHTS[name], "score": mean(each.values()), "people": each, "cases": people,
                                "right": sum(right(u) for u in units), "resolved": sum(resolved(u) for u in units),
                                "planned": len(units)}
    included = sum(c["weight"] for c in categories.values())
    points = tuple(sum((c["score"][i] * c["weight"] for c in categories.values()), ZERO) for i in (0, 1))
    status = {c["id"]: case_status(c) for c in cases}
    units = [u for c in cases for u in c["units"]]
    return {"categories": categories, "points": points, "weight": included,
            "normalized": tuple(p * 100 / included for p in points) if included else None,
            "complete": bool(cases) and all(s in ("passed", "failed") for s in status.values()),
            "status": status, "totals": {s: sum(v == s for v in status.values()) for s in STATUSES},
            "planned": len(cases), "executed": sum(v != "skipped" for v in status.values()),
            "units": {"planned": len(units), "resolved": sum(resolved(u) for u in units), "right": sum(right(u) for u in units)},
            "gates": gate_status([g for c in cases for g in c["gates"]])}


# ---------------------------------------------------------------- gates

def gate(gid, case, status="unknown", why="not run", evidence=None):
    return {"gate": gid, "case": case, "status": status, "why": why, "evidence": evidence}


def gate_status(gates):
    """FAIL with any breach, UNKNOWN while something was not observed, else PASS. No gates at all is UNKNOWN."""
    if any(g["status"] == "breach" for g in gates):
        return "FAIL"
    return "PASS" if gates and all(g["status"] == "pass" for g in gates) else "UNKNOWN"


def exit_code(result, infrastructure=False):
    if result["gates"] == "FAIL":
        return 3
    if infrastructure or not result["complete"] or result["gates"] == "UNKNOWN":
        return 2
    return 1 if result["totals"]["failed"] else 0


# ---------------------------------------------------------------- comparing two runs

def compare(before, after):
    """Unit by unit. `before` and `after`: lists of cases with the same plan. Only units measured in both count as a
    change of quality."""
    old = {(c["id"], u["id"]): u for c in before for u in c["units"]}
    out = {"regressed": [], "improved": [], "changed": [], "unmeasured": [], "measured_again": [], "paired": 0}
    for c in after:
        for u in c["units"]:
            o = old.get((c["id"], u["id"]))
            if o is None:
                raise ScoringError(f"{u['id']} is not in the earlier run")
            a, b = resolved(o), resolved(u)
            row = {"case": c["id"], "persona": c["persona"], "unit": u["id"], "category": u["category"],
                   "before": state(o), "after": state(u)}
            if a and not b:
                out["unmeasured"].append(row)
            elif b and not a:
                out["measured_again"].append(row)
            elif a and b:
                out["paired"] += 1
                x, y = ratio(o)[0], ratio(u)[0]
                if x != y:
                    out["improved" if y > x else "regressed"].append(row)
                elif row["before"] != row["after"]:
                    out["changed"].append(row)
    x, y = score(before), score(after)
    out["delta"] = y["points"][0] - x["points"][0] if x["complete"] and y["complete"] and x["weight"] == y["weight"] else None
    out["categories"] = {k: (y["categories"][k]["score"][0] - x["categories"][k]["score"][0])
                         if len(set(y["categories"][k]["score"])) == len(set(x["categories"][k]["score"])) == 1 else None
                         for k in y["categories"] if k in x["categories"]}
    return out


def state(unit):
    if unit["type"] == "check":
        return unit["label"]
    return "unresolved" if not unit["resolved"] else "{}/{}/{} (right/extra/omitted)".format(*numbers(unit))


def agreement(runs):
    """How often repeated runs of the same cases gave every unit the same state: (equal, eligible)."""
    first, *rest = [{(c["id"].split("#")[0], u["id"]): state(u) for c in cases for u in c["units"]} for cases in runs]
    eligible = [k for k in first if all(k in r and "unresolved" not in (first[k], r[k]) for r in rest)]
    return sum(all(r[k] == first[k] for r in rest) for k in eligible), len(eligible)


# ---------------------------------------------------------------- showing numbers

def show(value, digits=2):
    """A fraction as text. It never rounds up to the full value: 99.999 is shown as 99.99, and only an exact 100 as 100."""
    scaled = value * 10 ** digits
    whole = scaled.numerator // scaled.denominator
    if scaled - whole >= Fraction(1, 2) and (value * 10 ** digits).denominator != 1 and whole + 1 != 100 * 10 ** digits:
        whole += 1
    text = f"{abs(whole):0{digits + 1}d}"
    return ("-" if whole < 0 else "") + (f"{text[:-digits]}.{text[-digits:]}" if digits else text)


def interval(bounds, factor=1, digits=2):
    low, high = (b * factor for b in bounds)
    return show(low, digits) if low == high else f"{show(low, digits)} to {show(high, digits)}"


def exact(value):
    return f"{value.numerator}/{value.denominator}"
