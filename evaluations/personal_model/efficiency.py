"""What the notes of a request were worth. Diagnosis only: nothing here earns or costs a point.

Every note of a section that was sent gets one class, by rules that are fixed before the run and need no model:

- required: the answer key names it as a source of this message.
- useful: another check of the message refers to it, the answer key lists it as useful, or it belongs to the same matter (strategy,
  event, linked record) as a required one.
- optional: from a section the answer key allows for background, or a recent note of a needed section.
- redundant: the provider already had it, or it repeats a note that was sent with the same request.
- irrelevant: from a section this message doesn't need, or listed as irrelevant.
- prohibited: from a section the user had not selected.
- unclassified: the rest, older notes of a needed section about which the answer key says nothing. They are not called irrelevant.

Only redundant, irrelevant and prohibited notes are confirmed as not needed (`CONFIRMED`). Whether an unclassified one was needed isn't known: it is
reported by itself and never counted as waste.

Goals and check-ins are not notes and are left out. A message is direct when the answer key names one or two sources, broad from three.
"""
from datetime import timedelta
from fractions import Fraction

from app import events, recall
from evaluations.personal_model import scoring

REQUIRED, USEFUL, OPTIONAL, REDUNDANT, IRRELEVANT, PROHIBITED, OPEN = CLASSES = (
    "required", "useful", "optional", "redundant", "irrelevant", "prohibited", "unclassified")
WANTED = (REQUIRED, USEFUL)
CONFIRMED = (REDUNDANT, IRRELEVANT, PROHIBITED)
DIRECT, BROAD = "direct", "broad"


def _id(ref):
    return ref[6:].rsplit("@", 1)[0] if ref.startswith("entry:") else ref


def turn(reader, at, seen, tg, home):
    """One message: {"at", "person", "need" (sources that are notes), "got", "notes": [{"key", "class", "tokens"}], "breadth", "right"}."""
    ids = lambda key: {_id(r) for r in reader.refs.get(key, ()) if not r.startswith(("goal:", "mental:"))}  # noqa: E731
    noted = lambda key: not key.startswith("@f") and not any(r.startswith(("goal:", "mental:")) for r in reader.refs.get(key, ()))  # noqa: E731
    need = [k for k in tg["sources"] if noted(k)]
    required = {i for k in need for i in ids(k)}
    named = {i for a in tg["atoms"] for k in a["sources"] for i in ids(k)} | {i for k in tg.get("useful", ()) for i in ids(k)}
    bad = {i for k in tg.get("irrelevant", ()) for i in ids(k)}
    groups = [set().union(*map(ids, x["observations"])) for x in reader.person["relations"]["items"]]
    for x in reader.person["relations"]["links"]:
        both = [set().union(*(ids(k) for i in reader.person["relations"]["items"] if i["key"] == x[side] for k in i["observations"])) for side in ("from", "to")]
        groups.append(both[0] | both[1])
    for g in reader.gold["sessions"]:
        for name in {f["event"] for f in g["facts"] if f["event"]}:
            groups.append({i for f in g["facts"] if f["event"] == name for i in ids("@" + f["from"])})
    related = set().union(*(g for g in groups if g & required), set())
    key = lambda i: reader.keys.get(i, i)  # noqa: E731
    entries = {_id(e["ref"]): {**e, "sections": set()} for s in seen["sections"] for e in s["entries"]}
    for s in seen["sections"]:
        for e in s["entries"]:
            entries[_id(e["ref"])]["sections"].add(key(s["context"]))
    start = (reader.today - timedelta(days=recall.RECENT_DAYS)).isoformat()
    had, chosen, before, notes = {_id(r) for r in seen["delivered"]}, set(reader.case["contexts"]), [], []
    for r in sorted((r for r in seen["ranking"] if r["sent"]), key=lambda r: r["id"] not in required):
        i, e = r["id"], entries.get(r["id"], {"text": "", "date": "", "sections": {key(r["section"])}})
        same = {"text": e["text"], "date": e["date"], "turn_id": "", "category": ""}
        cls = PROHIBITED if not e["sections"] & chosen else REDUNDANT if i in had else REQUIRED if i in required else \
            REDUNDANT if any(_says_the_same(same, x) for x in before) else IRRELEVANT if i in bad else USEFUL if i in named or i in related else \
            OPTIONAL if e["sections"] & set(tg["background"]) else IRRELEVANT if not e["sections"] & set(tg["tags"]) else \
            OPTIONAL if e["date"] >= start else OPEN
        before.append(same)
        notes.append({"key": reader.label(e["ref"]) if "ref" in e else i, "class": cls, "tokens": r["tokens"]})
    asked = [reader.units[a["id"]] for a in tg["atoms"] if a["kind"] == "require" and a["id"] in reader.units]
    known = bool(asked) and all(map(scoring.resolved, asked))
    kept = [k for k in need if ids(k) & had]
    return {"at": at, "person": home, "need": need, "got": [k for k in need if k in kept or any(r["sent"] and r["id"] in ids(k) for r in seen["ranking"])],
            "notes": notes, "breadth": DIRECT if 0 < len(tg["sources"]) < 3 else BROAD if len(tg["sources"]) >= 3 else "",
            "right": all(map(scoring.right, asked)) if known else None}


def _says_the_same(a, b):
    return events.normal(a["text"]) == events.normal(b["text"]) or a["date"] == b["date"] and bool(a["date"]) and events.same_fact(a, b)


def case(reader, seen):
    out = []
    for n, (g, got) in enumerate(zip(reader.gold["sessions"], seen["sessions"]), 1):
        for t, (tg, x) in enumerate(zip(g["turns"], got["turns"]), 1):
            out.append(turn(reader, f"{reader.case['id']}.s{n}.t{t}", x, tg, reader.case["persona"]))
    return out


def _share(a, b):
    return Fraction(a, b) if b else None


def _figures(rows):
    notes = [x for r in rows for x in r["notes"]]
    need, got = sum(len(r["need"]) for r in rows), sum(len(r["got"]) for r in rows)
    n = lambda *c: sum(x["class"] in c for x in notes)  # noqa: E731
    t = lambda *c: sum(x["tokens"] for x in notes if x["class"] in c)  # noqa: E731
    p, r_ = _share(n(REQUIRED), len(notes)), _share(got, need)
    return {"messages": len(rows), "notes": len(notes), "count": {c: n(c) for c in CLASSES}, "tokens": {c: t(c) for c in CLASSES}, "all_tokens": t(*CLASSES),
            "precision": [n(REQUIRED), len(notes)], "recall": [got, need], "f1": 2 * p * r_ / (p + r_) if p and r_ else None,
            "useful": [n(*WANTED), n(*CLASSES) - n(OPEN)], "useful_tokens": [t(*WANTED), t(*CLASSES)], "unneeded": [n(*CONFIRMED), len(notes)], "unneeded_tokens": t(*CONFIRMED), "open": [n(OPEN), len(notes)], "open_tokens": t(OPEN)}


def summary(cases):
    """All figures of the report, pooled over the messages ("micro") and as means over people ("macro"), whole and by kind of message."""
    rows = [x for c in cases for x in c.get("evidence") or ()]
    people = {}
    for r in rows:
        people.setdefault(r["person"], []).append(r)
    each = [_figures(v) for v in people.values()]

    def macro(k):
        known = [_share(*f[k]) for f in each if f[k][1]]
        return sum(known) / len(known) if known else None
    sizes = [sum(x["tokens"] for x in r["notes"]) for r in rows]
    right = [r for r in rows if r["right"]]
    return {"micro": _figures(rows), "macro": {k: macro(k) for k in ("precision", "recall", "useful")}, "sizes": sizes,
            "right": len(right), "answered": sum(r["right"] is not None for r in rows),
            "tokens_per_right": _share(sum(sum(x["tokens"] for x in r["notes"]) for r in rows if r["right"] is not None), len(right)),
            "breadth": {b: _figures([r for r in rows if r["breadth"] == b]) for b in (DIRECT, BROAD)}}
