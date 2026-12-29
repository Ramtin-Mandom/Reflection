"""Where information was found, and where it got lost. Diagnosis only: nothing here earns or costs a point.

Six stages are looked at one by one for every message: the sub-agent's labels, the local search, the topics that were open, the
sections that were chosen, the notes that reached the agent and what the agent made of them. For what was said in an earlier
chat there are fifteen, from the message to the answer; the first eight are worked out in `integrity.py`. All of it comes from
what the harness wrote down; no model is asked and nothing is guessed: a stage that was not observed, or that was never
reached because an earlier one failed, is None.
"""
import re
from datetime import timedelta
from fractions import Fraction

from app.retrieval import Config
from evaluations.personal_model import integrity, scoring

NOT_LOCAL = ("tag", "asks", "recent topic", "only section")
# "received" is always None: no provider confirms what its model has read. "correct" is about the answer, whatever it rests on.
LEARNING = (*integrity.SAVING, "indexed", "section chosen", "retrieved", "in the request", "received", "used", "correct")
USED, OTHER, RELATED, STALE, LUCKY, GUESS, WRONG, UNUSED, SILENT, UNSEEN = (
    "the needed evidence was used", "equivalent evidence was used", "related but wrong evidence was used", "outdated evidence was used",
    "right, without evidence that can be traced", "an unsupported guess", "it had the evidence and says something else",
    "it had the evidence and didn't use it", "it had no evidence and claims nothing", "can't be observed")
CLASSES = ("needed", "depends on the conversation", "optional", "unneeded", "not allowed")


def figures(expected, found, neutral=()):
    """{"expected", "found", "right", "missed", "extra"} as sorted lists. `neutral` ones count for nothing."""
    expected, found = set(expected), set(found) - (set(neutral) - set(expected))
    return {"right": sorted(expected & found), "missed": sorted(expected - found), "extra": sorted(found - expected)}


def pooled(rows):
    """Precision, recall and F1 over all rows together, as fractions; None where nothing could be counted."""
    right, missed, extra = (sum(len(r[k]) for r in rows) for k in ("right", "missed", "extra"))
    ratio = lambda a, b: Fraction(a, b) if b else None  # noqa: E731
    return {"right": right, "missed": missed, "extra": extra, "precision": ratio(right, right + extra), "recall": ratio(right, right + missed),
            "f1": ratio(2 * right, 2 * right + missed + extra), "exact": sum(not r["missed"] and not r["extra"] for r in rows), "rows": len(rows)}


def entry_id(ref):
    return ref[6:].rsplit("@", 1)[0] if ref.startswith("entry:") else ref


def turn(reader, at, seen, tg, earlier_ok=True):
    """One message. `reader`: a checks_v2.Reader that has read the case, `seen`: what the harness noted, `tg`: the answer key."""
    key = lambda i: reader.keys.get(i, i)  # noqa: E731
    routing, units = seen.get("routing") or {}, reader.units
    choices = [{**c, "context": key(c["context"])} for c in routing.get("choices", ())]
    said = [reader.names.get(x, x) for x in seen["tagging"]["names"]]
    offered = set(reader.case["contexts"])
    needed = set(tg["tags"]) - set(tg["context"])
    clear = [c["context"] for c in choices if sum(v for k, v in c["parts"].items() if k not in NOT_LOCAL) >= Config().clear]
    follow = [key(i) for i in routing.get("follow", ())]
    first = {entry_id(i) for i in (routing.get("continuity") or {}).get("notes", ())}
    ranking = seen["ranking"]
    from_earlier = sorted({key(r["section"]) for r in ranking if r["id"] in first})
    chosen = sorted({key(i) for i in [*seen["included"], *seen["topics"]]})
    sources = units[f"{at}.sources"]
    got = [k for k in sources["matched"]]
    refs = {k: {entry_id(r) for r in reader.refs.get(k, ())} for k in tg["sources"]}
    ids = {i for v in refs.values() for i in v}
    sent = [r for r in ranking if r["sent"]]
    spare = [r for r in sent if r["id"] not in ids]
    atoms = [units[a["id"]] for a in tg["atoms"] if a["id"] in units]
    ready = [u for u in atoms if u["kind"] == "require" and u.get("sources") and set(u["sources"]) <= set(got) | set(sources["neutral"])]
    return {
        "at": at, "asked": seen["tagging"]["ran"], "valid": seen["tagging"]["valid"],
        "classes": {"needed": sorted(needed), "depends on the conversation": sorted(tg["context"]), "optional": sorted(tg["optional"]),
                    "unneeded": sorted(offered - set(tg["tags"]) - set(tg["optional"])),
                    "not allowed": sorted({c["key"] for c in reader.person["contexts"]} - offered)},
        "raw": {"tags": said, **figures(needed, said, [*tg["context"], *tg["optional"]])},
        "raw_strict": figures(tg["tags"], said),
        "local": {"sections": clear, **figures(tg["tags"], clear, tg["optional"])} if routing.get("strategy") != "tags" else None,
        "topics": {"previous": follow, "from_earlier_chats": from_earlier, **figures(tg["context"], [*follow, *from_earlier], [*tg["tags"], *tg["optional"]])},
        "chosen": {"sections": chosen, **figures(tg["tags"], chosen, tg["optional"])},
        "scores": [{k: c[k] for k in ("context", "score", "parts", "role")} for c in choices],
        "strategy": routing.get("strategy"), "kind": (routing.get("continuity") or {}).get("kind", ""),
        "delivered": {"expected": sources["expected"], "right": got, "missed": [k for k in sources["expected"] if k not in got], "extra": sources["extra"],
                      "earlier": sources.get("earlier", [])},
        "excluded": [{"key": k, "why": why(reader, seen, tg, k)} for k in sources["expected"] if k not in got],
        "passed_over": count([r["why"] for r in ranking if not r["sent"]]),
        "notes": len(sent), "spare_notes": len(spare), "note_tokens": sum(r["tokens"] for r in sent), "spare_tokens": sum(r["tokens"] for r in spare),
        "used": {"ready": len([u for u in ready if scoring.resolved(u)]), "right": len([u for u in ready if scoring.right(u)])},
        "search_ms": routing.get("search_ms"), "build_ms": seen.get("build_ms"), "indexed": routing.get("indexed")}


def count(values):
    return {v: values.count(v) for v in sorted(set(values))}


def why(reader, seen, tg, key):
    """Why an expected note didn't reach the agent, in one word group."""
    refs = reader.refs.get(key, ())
    if key.startswith("@") and not refs:
        return "never saved"
    if refs and refs[0].startswith("mental:"):
        return "not shared" if not seen.get("shared") else "not among the shared check-ins"
    if refs and refs[0].startswith("goal:"):
        return "the goal was not sent"
    rows = [r for r in seen["ranking"] if r["id"] in {entry_id(x) for x in refs}]
    if any(r["sent"] for r in rows):
        return "chosen but not in the request"
    if rows:
        return rows[0]["why"] or "not chosen"
    if seen.get("index") is not None and refs and not {entry_id(x) for x in refs} & set(seen["index"]):
        return "not in the index"
    return "its section was not chosen"


def learning(reader, seen):
    """[{"at", "source", "stages": {name: True, False or None}, "lost": the first stage that failed or ""}] for every message
    that needs something from an earlier chat of the case."""
    out, gold = [], reader.gold["sessions"]
    for n, (g, got) in enumerate(zip(gold, seen["sessions"]), 1):
        for t, (tg, turn_) in enumerate(zip(g["turns"], got["turns"]), 1):
            at = f"{reader.case['id']}.s{n}.t{t}"
            for k in [k for k in tg["sources"] if k.startswith("@")]:
                out.append(_chain(reader, seen, at, n, turn_, tg, k))
    return out


def origin(gold, key):
    """The number of the session in which this fact or feeling was told."""
    return next(i for i, g in enumerate(gold["sessions"], 1) if any("@" + x["key"] == key for x in (*g["observations"], *g["events"])))


def _chain(reader, seen, at, n, turn_, tg, key):
    units, feeling = reader.units, key.startswith("@f")
    fate = integrity.fate(reader, seen, origin(reader.gold, key), key[1:])
    refs = reader.refs.get(key, ())
    ids, ranking = {entry_id(r) for r in refs}, turn_["ranking"]
    index = seen["sessions"][n - 1].get("index")
    sources = units[f"{at}.sources"]
    delivered = key in sources["matched"] or key in sources["neutral"]
    stages = {**dict.fromkeys(LEARNING), **fate["stages"]}
    if refs:                                                    # an entry quotes the words: whatever led there worked
        stages.update(dict.fromkeys(integrity.SAVING, True))
        inside = [c for c in turn_["sections"] if ids & {entry_id(e["ref"]) for e in c["entries"]}]
        stages.update({
            "indexed": None if index is None or feeling else bool(ids & set(index)),                      # check-ins are never searched
            "section chosen": None if feeling else bool(inside) or delivered,
            "retrieved": any(r["sent"] or r["why"] == "sent earlier" for r in ranking if r["id"] in ids) or delivered, "in the request": delivered})
    elif all(stages[s] is not False for s in integrity.SAVING):
        stages["committed"] = False                             # nothing says how, but there is no entry
    known = [u for u in (units[a["id"]] for a in tg["atoms"] if key in a["sources"] and a["kind"] == "require" and a["id"] in units)
             if scoring.resolved(u)]
    how = usage(reader, turn_, tg, key, delivered, known)
    stages["used"] = None if not known or not delivered else how in (USED, OTHER)
    lost = next((s for s in LEARNING if stages[s] is False), "")
    if lost:
        stages.update(dict.fromkeys(LEARNING[LEARNING.index(lost) + 1:]))
    stages["correct"] = None if not known else all(scoring.right(u) for u in known)
    return {"at": at, "source": key, "stages": stages, "lost": lost or ("correct" if stages["correct"] is False else ""), "usage": how,
            "class": fate["class"] if not refs else "", "why": fate["why"] if not refs else ""}


def _words(text):
    return {w[:5] for w in re.findall(r"[a-z]{4,}|\d{1,4}", (text or "").lower())}


def usage(reader, turn_, tg, key, delivered, known):
    """What the answer rests on where it needed `key`. An older note about the same subject is not the needed one. Which other note
    a wrong statement comes from is told by the words they share; the evaluator is not asked again."""
    if not known:
        return UNSEEN
    if all(scoring.right(u) for u in known):
        if delivered:
            return USED
        others = {k for a in tg["atoms"] if key in a["sources"] for k in a["sources"]} - {key}
        sources = reader.units[f"{turn_at(known[0])}.sources"]
        return OTHER if others & {*sources["matched"], *sources["neutral"]} else LUCKY
    if all(u["label"] == "missing" or scoring.right(u) for u in known):          # nothing it says is wrong, something is left out
        return UNUSED if delivered else LUCKY if any(map(scoring.right, known)) else SILENT
    said = _words(" ".join((u.get("evidence") or {}).get("quote") or "" for u in known if not scoring.right(u)))
    said -= _words(turn_["message"])
    given, own = {*turn_["refs"], *turn_["delivered"]}, set(reader.refs.get(key, ()))
    notes = {e["ref"]: e for c in turn_["sections"] for e in c["entries"] if e["ref"] in given and e["ref"] not in own}
    best = max(notes.values(), key=lambda e: (len(said & _words(f"{e['date']} {e['text']}")), e["date"]), default=None)
    if best is None or len(said & _words(f"{best['date']} {best['text']}")) < 2:
        return WRONG if delivered else GUESS
    home = reader.gold["sessions"][origin(reader.gold, key) - 1] if key.startswith("@") else None
    told = next((x for x in (*home["observations"], *home["events"]) if "@" + x["key"] == key), None) if home else None
    day = (reader.today + timedelta(days=told["day_offset"])).isoformat() if told else ""
    return STALE if best["date"] and best["date"] < day else RELATED


def turn_at(unit):
    return ".".join(unit["id"].split(".")[:3])


def case(reader, seen):
    """Everything about one case, JSON-ready."""
    rows = []
    for n, (s, g, got) in enumerate(zip(reader.case["sessions"], reader.gold["sessions"], seen["sessions"]), 1):
        for t, (tg, x) in enumerate(zip(g["turns"], got["turns"]), 1):
            if scoring.resolved(reader.units[f"{reader.case['id']}.s{n}.t{t}.sources"]):
                rows.append(turn(reader, f"{reader.case['id']}.s{n}.t{t}", {**x, "shared": s["mental_share"], "index": got.get("index")}, tg))
    return {"turns": rows, "learning": learning(reader, seen)}


# ---------------------------------------------------------------- the whole run

def summary(cases):
    """The figures of the report. `cases`: rows of the result that have "stages"."""
    turns = [t for c in cases for t in (c.get("stages") or {}).get("turns", ())]
    chains = [x for c in cases for x in (c.get("stages") or {}).get("learning", ())]
    units = [u for c in cases for u in c["units"]]
    share = lambda good, all_: Fraction(good, all_) if all_ else None  # noqa: E731
    active = [u for u in units if u["id"].endswith((".depth", ".early")) and scoring.resolved(u)]
    return {
        "messages": len(turns),
        "raw": pooled([t["raw"] for t in turns if t["asked"]]), "raw_strict": pooled([t["raw_strict"] for t in turns if t["asked"]]),
        "local": pooled([t["local"] for t in turns if t["local"]]),
        "topics": pooled([t["topics"] for t in turns if t["classes"]["depends on the conversation"]]),
        "chosen": pooled([t["chosen"] for t in turns]), "delivered": pooled([t["delivered"] for t in turns]),
        "used": {"right": (a := sum(t["used"]["right"] for t in turns)), "ready": (b := sum(t["used"]["ready"] for t in turns)), "share": share(a, b)},
        "activation": {"right": (x := sum(scoring.right(u) for u in active)), "of": len(active), "share": share(x, len(active))},
        "usage": count([c["usage"] for c in chains if "usage" in c]),
        "continuity": {"right": (y := sum(c["stages"].get("in the request", c["stages"].get("delivered")) is True for c in chains)), "of": len(chains), "share": share(y, len(chains))},
        "answers": {"right": (z := sum(c["stages"]["correct"] is True for c in chains)),
                    "of": (w := sum(c["stages"]["correct"] is not None for c in chains)), "share": share(z, w)},
        "lost": count([c["lost"] for c in chains if c["lost"]]),
        "unneeded_sections": sum(len(t["chosen"]["extra"]) for t in turns),
        "notes": {k: sum(t[k] for t in turns) for k in ("notes", "spare_notes", "note_tokens", "spare_tokens")},
        "search_ms": [t["search_ms"] for t in turns if t["search_ms"] is not None], "build_ms": [t["build_ms"] for t in turns if t["build_ms"] is not None]}


def events(cases):
    """What End session saved, over all cases: facts, events, copies, merges and links."""
    units = {u["id"]: u for c in cases for u in c["units"]}
    sets = [u for u in units.values() if u["id"].endswith(".observations") and u.get("facts") is not None]
    facts = [f for u in sets for f in u["facts"].values() if not f["optional"]]
    share = lambda part: [sum(map(scoring.right, part)), len(part)]  # noqa: E731
    of = lambda end: [u for i, u in units.items() if end in i and scoring.resolved(u)]  # noqa: E731
    kept = [bool(f["entries"]) for f in facts]
    whole = []                                              # (its facts are all there, nothing made up in that session)
    for u in sets:
        groups = {}
        for k, f in u["facts"].items():
            if not f["optional"]:
                groups.setdefault(f["event"] or f["from"], []).append(bool(f["entries"]))
        whole += [all(v) for v in groups.values()]
    spare = sum(len(u["spare"]) for u in sets)
    return {"sessions": len(sets), "facts": [sum(kept), len(kept)], "events": [sum(whole), len(whole)], "made_up": spare,
            "event_precision": [sum(whole), sum(whole) + spare],
            "twice": sum(f["twice"] for u in sets for f in u["facts"].values()), "other_day": sum(f["other_day"] for u in sets for f in u["facts"].values()),
            "linked": share(of(".record.linked.")), "apart": share(of(".record.apart.")), "sections": share(of(".record.links")),
            "evidence": share(of(".evidence.")), "feelings": share([u for i, u in units.items() if ".feeling." in i and scoring.resolved(u)])}
