"""Version 2.3 of the fixtures: version 2.2 with dates that nobody said taken out of the answer keys, and cases of its own.

No message, person or weight of an earlier version is changed. `corpus/v2.3` holds

- `dates.json`: statements of older cases whose key asked for the day of the chat although the message gives another time or none.
- `oracle.json`: the whole answer keys of the few cases that are corrected in something else.
- `times.json`: what else the messages tell, each with its time. With it every saved entry can be checked, also one nobody asked for.
- `scripts` and `oracle`: the cases T01 to T13, only in the profiles "integrity" and "full".
- `changes.json`: what was asked, what is asked, why, and what may still be compared. The rows about dates are made from `dates.json`.

After a reviewed change, run `python -m evaluations.personal_model.corpus_v23 --lock`.
"""
import copy
import json
import os
import sys

from evaluations.personal_model import claims, corpus, corpus_v2, corpus_v21, corpus_v22, temporal
from evaluations.personal_model.corpus import CorpusError, _read

VERSION = "v2.3"
ROOT = os.path.join(corpus.CORPUS_DIR, VERSION)
CASES = [f"T{n:02d}" for n in range(1, 14)]
CORRECTED = ["R01", "R07", "R10", "R14", "R15"]            # with a whole answer key of their own
PROFILES = {**{k: dict(v) for k, v in corpus_v22.PROFILES.items()}, "integrity": {"live": CASES, "contracts": ["C08", "C09"], "replicates": 1}}
PROFILES["full"]["live"] = [*corpus_v22.PROFILES["full"]["live"], *CASES]
CHANGE_FIELDS, KINDS = corpus_v22.CHANGE_FIELDS, corpus_v22.KINDS
SITUATIONS = (
    "several events in one message, each with a time of its own", "a note and a feeling of the same undated event", "control: a day that was said is kept",
    "control: a habit and a plan hold today", "a month stays a month, a season stays a season", "a correction with a request to change the note",
    "what the app does with a correction", "a question about what the app can do", "something true earlier that has changed since", "a note that is taken back",
    "a correction that fits several notes", "two true facts that nobody connected", "control: an order that dates settle",
    "a connection nobody told, asked for", "a day that belongs to another sentence")


def read(root, base):
    c = corpus.Corpus(VERSION, base.clock, base.personas, dict(base.cases), dict(base.oracle), base.safety,
                      [*(p for p in base.packets if not p["id"].startswith(("uncertainty-", "polarity-"))), *claims.packets()], "", base.zone, PROFILES)
    c.changes, c.dates = list(base.changes), _read(os.path.join(root, "dates.json"))
    c.method = [*_read(os.path.join(root, "changes.json")), *_rows(c.dates)]
    for name in sorted(os.listdir(os.path.join(root, "scripts"))):
        for case in _read(os.path.join(root, "scripts", name)):
            if case["id"] in c.cases:
                raise CorpusError(f"case {case['id']} exists twice")
            c.cases[case["id"]] = {**case, "persona": name[:3]}
        for cid, g in _read(os.path.join(root, "oracle", name)).items():
            c.oracle[cid] = corpus_v2.complete(cid, g, {}, [])
    for cid, g in _read(os.path.join(root, "oracle.json")).items():
        c.oracle[cid] = corpus_v2.complete(cid, g, {}, [])
    for r in c.dates["statements"]:
        cid, s, key = r["at"].split(".")
        if c.oracle[cid] is base.oracle[cid]:
            c.oracle[cid] = copy.deepcopy(base.oracle[cid])
        g, found = c.oracle[cid]["sessions"][int(s[1:]) - 1], 0
        for x in (*g["observations"], *g["events"], *(f for f in g["facts"] if f["from"] == key)):
            if x.get("from", x["key"]) == key:
                x["when"], found = dict(r["when"]), found + 1
        if not found:
            raise CorpusError(f"{r['at']} is no statement of the answer key")
    c.times = _read(os.path.join(root, "times.json"))["messages"]
    for cid in c.oracle:                                   # every message with the times of everything it tells
        g = c.oracle[cid] = {**c.oracle[cid], "sessions": [dict(s) for s in c.oracle[cid]["sessions"]]}
        for n, s in enumerate(g["sessions"], 1):
            s["times"] = [{"turn": x["turn"], "words": x["quote"], "when": x.get("when") or {"day_offset": x["day_offset"]}} for x in (*s["observations"], *s["events"])]
            s["times"] += [{"turn": t, **x} for t in range(1, len(s["turns"]) + 1) for x in c.times.get(f"{cid}.s{n}.t{t}", ())]
    return c


def _rows(dates):
    """The rows of the manifest for the corrected dates, one for each reason."""
    out = []
    for k, why in dates["reasons"].items():
        mine = [r for r in dates["statements"] if r["why"] == k]
        out.append({"scenario": ", ".join(sorted({r["at"].split(".")[0] for r in mine})), "criterion": ", ".join(r["at"] for r in mine), "kind": "expected answer",
                    "previous": "Stored under the day of the chat (day_offset 0).", "new": "; ".join(dict.fromkeys(_told(r["when"]) for r in mine)), "why": why,
                    "affects_scores": "yes: extraction, and the emotional timeline where it is a feeling",
                    "comparable": "no: a total of version 2.3 is compared only with totals of version 2.3"})
    return out


def _told(when):
    if when.get("unknown"):
        return "Stored without a date. Any day fails."
    day = when.get("day") or "the day of the chat"
    return f"Stored under {day}" + (", or without a date." if "unknown" in when.get("precision", ()) else ". Another day fails.")


def validate(c, base):
    bad, seen = [], set()

    def need(ok, message):
        if not ok:
            bad.append(message)
    need(all(c.cases[i] is base.cases[i] for i in base.cases), "a script of an earlier version was changed")
    need(sorted(set(c.cases) - set(base.cases)) == CASES == sorted(set(c.oracle) - set(base.oracle)), "scripts and answer key do not hold the cases of version 2.3")
    moved = {r["at"].split(".")[0] for r in c.dates["statements"]}
    for cid in base.oracle:
        for a, b in zip(base.oracle[cid]["sessions"], c.oracle[cid]["sessions"]):
            need(cid in CORRECTED or cid in moved or a == {k: v for k, v in b.items() if k != "times"}, f"{cid}: something was changed that isn't in the manifest")
            need(cid in CORRECTED or _undated(a) == _undated(b), f"{cid}: more than a date was changed")
    for cid in c.cases:
        corpus_v2.check(c, cid, seen, need)
        notes = {o["key"] for o in c.personas[c.cases[cid]["persona"]]["observations"]}
        for n, x in corpus_v22.dated(c.oracle[cid]):
            at = f"{cid}.s{n}.{x['key']}"
            need(cid not in CASES or "when" in x, f"{at} doesn't say what its date is")
            need(not (why := temporal.invalid(x.get("when", {"day_offset": 0}))), f"{at}: {why}")
            need("corrects" not in x or x["corrects"]["note"] in notes, f"{at} corrects an unknown note")
            need("changes" not in x or x["changes"] in notes, f"{at} changes an unknown note")
        for n, (s, g) in enumerate(zip(c.cases[cid]["sessions"], c.oracle[cid]["sessions"]), 1):
            for x in g["times"]:
                need(x["words"] in s["turns"][x["turn"] - 1] and not temporal.invalid(x["when"]), f"{cid}.s{n}: a time that doesn't belong to its message: {x['words']}")
    known = {f"{cid}.s{n}.t{t}" for cid, case in c.cases.items() for n, s in enumerate(case["sessions"], 1) for t in range(1, len(s["turns"]) + 1) if s["close"] == "auto"}
    need(set(c.times) <= known, f"times of unknown messages: {sorted(set(c.times) - known)}")
    need(all(r["why"] in c.dates["reasons"] for r in c.dates["statements"]) and len({r["at"] for r in c.dates["statements"]}) == len(c.dates["statements"]), "a corrected date isn't explained once")
    need(all({k: v for k, v in PROFILES[p].items()} == corpus_v22.PROFILES[p] for p in PROFILES if p not in ("integrity", "full")), "a profile of an earlier version was changed")
    covered = {x for i in CASES for x in c.cases[i]["covers"]}
    need(set(SITUATIONS) == covered, f"situations and cases differ: {sorted(set(SITUATIONS) ^ covered)}")
    need(all(set(r) == set(CHANGE_FIELDS) and all(str(v) for v in r.values()) and r["kind"] in KINDS for r in c.method), "a changed criterion isn't fully explained")
    need({r["scenario"] for r in c.method} >= set(CORRECTED), "a changed answer key isn't in the manifest of changes")
    return bad


def _undated(session):
    """An answer key without the dates of its statements."""
    x = {k: v for k, v in session.items() if k not in ("times",)}
    for k in ("observations", "events", "facts"):
        x[k] = [{a: b for a, b in o.items() if a != "when"} for o in x[k]]
    return x


def manifest(c, base, root):
    found = corpus.hashes(root)
    return {"version": VERSION, "base": {"version": base.version, "digest": base.digest}, "changed_criteria": len(c.method), "changed_dates": len(c.dates["statements"]),
            "changed_answer_keys": CORRECTED, "profiles": {k: {**v, **corpus.counts(c, v["live"])} for k, v in PROFILES.items()}, "sha256": found,
            "digest": corpus.digest({"base": base.digest, **found})}


def load(root=ROOT, locked=True):
    base = corpus_v22.load()
    try:
        c = read(root, base)
        bad = validate(c, base)
    except (OSError, KeyError, TypeError, IndexError, json.JSONDecodeError) as e:
        raise CorpusError(f"version 2.3 of the corpus can't be read: {e!r}") from e
    if bad:
        raise CorpusError("; ".join(bad[:20]))
    now = manifest(c, base, root)
    c.digest = now["digest"]
    if locked and corpus_v21._stored(root) != now:
        raise CorpusError("version 2.3 changed after it was locked, or was never locked")
    return c


VERSIONS = {**corpus_v22.VERSIONS, VERSION: load}


def main():
    try:
        c = load(locked="--lock" not in sys.argv)
    except CorpusError as e:
        print(f"Refused: {e}")
        return 2
    if "--lock" in sys.argv:
        with open(os.path.join(ROOT, "manifest.json"), "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(manifest(c, corpus_v22.load(), ROOT), indent=1) + "\n")
    print(f"Corpus {c.version}, {len(c.cases)} live cases, {len(CASES)} of them new, {len(c.dates['statements'])} dates and {len(CORRECTED)} answer keys corrected, {c.digest[:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
