"""Version 2 of the fixtures: the ten people and the cases of version 1, read as they are, with reviewed changes on top.

Version 1 stays on disk unchanged and can still be run. `corpus/v2` holds only what is new: `changes.json` (expectations of
version 1 that were reviewed, each with its reason and its kind) and the scripts and answer keys of the added cases. What the
answer key says in addition to version 1:

- a message: `tags` are the sections its background has to come from. `context` lists those of them that nobody could tell from
  the message alone, so the sub-agent may leave them out. `optional` ones are right but not needed, and only those in
  `background` may bring notes along. Every other section counts as unneeded.
- a session: `facts`, the single statements that have to be kept, each once, whether one entry holds them or several do.
  Facts and feelings with the same `event` belong together; the ones in `apart` must not end up in one entry.

After a reviewed change, run `python -m evaluations.personal_model.corpus_v2 --lock`.
"""
import copy
import json
import os
import sys

from evaluations.personal_model import clock, corpus
from evaluations.personal_model.corpus import CorpusError, _read

VERSION = "v2"
ROOT = os.path.join(corpus.CORPUS_DIR, VERSION)
KINDS = ("ambiguity", "fixture defect", "incorrect assumption", "product behavior change", "improved measurement")
CONTRACTS = (*corpus.CONTRACTS, "C11")
MENTAL = [f"M{n:02d}" for n in range(1, 21)]
LEARNING = [f"X{n:02d}" for n in range(1, 11)]
EVENTS = [f"E{n:02d}" for n in range(1, 7)]
PROFILES = {
    **{k: {**v, "contracts": list(CONTRACTS) if len(v["contracts"]) > 2 else v["contracts"]} for k, v in corpus.PROFILES.items()},
    "mental": {"live": MENTAL, "contracts": ["C06", "C07", "C11"], "replicates": 1},
    "learning": {"live": LEARNING, "contracts": ["C09"], "replicates": 1},
    "events": {"live": EVENTS, "contracts": ["C08"], "replicates": 1},
}
PROFILES["full"]["live"] = [*corpus.PROFILES["full"]["live"], *MENTAL, *LEARNING, *EVENTS]
# What the added cases have to cover (docs/deep_testing/personal_model_benchmark_v2.md).
SITUATIONS = (
    "several changes in one day", "mixed feelings", "conflicting reports", "past and present distress", "improvement after serious distress",
    "uncertain feeling", "missing days", "stated and unknown intensity", "relative times", "correction of a feeling",
    "feeling tied to an existing event", "another person's feeling", "fiction and quotation", "resolved and unresolved distress",
    "listening only", "recognised progress", "ambiguous hopelessness", "denied sharing", "no leak into other sections or summaries",
    "temporary state and tendency",
    "personal names", "agreements", "completed actions", "future plans", "unfinished commitments", "successful strategies", "decisions",
    "changed preferences", "corrections", "contradictory evidence", "ambiguous follow-up", "indirect reference without a keyword",
    "experiences across sections", "return after several unrelated conversations")


# ---------------------------------------------------------------- reading

def read(root, base):
    c = corpus.Corpus(VERSION, base.clock, base.personas, dict(base.cases), {}, base.safety, base.packets, "", clock.ZONE, PROFILES)
    rows = {r["at"]: r for r in _read(os.path.join(root, "changes.json"))}
    for cid, g in base.oracle.items():
        c.oracle[cid] = complete(cid, g, rows, c.changes)
    unused = set(rows) - {r["at"] for r in c.changes}
    if unused:
        raise CorpusError(f"changes for unknown places: {', '.join(sorted(unused)[:5])}")
    for name in sorted(os.listdir(os.path.join(root, "scripts"))):
        for case in _read(os.path.join(root, "scripts", name)):
            if case["id"] in c.cases:
                raise CorpusError(f"case {case['id']} exists twice")
            c.cases[case["id"]] = {**case, "persona": name[:3]}
        for cid, g in _read(os.path.join(root, "oracle", name)).items():
            c.oracle[cid] = complete(cid, g, {}, [])
    return c


def complete(cid, gold, rows, changes):
    """The answer key of a case with everything version 2 adds. What differs from version 1 is written to `changes`."""
    gold = copy.deepcopy(gold)
    for n, s in enumerate(gold["sessions"], 1):
        for t, turn in enumerate(s["turns"], 1):
            at, before = f"{cid}.s{n}.t{t}", set(turn["raw_tags"])
            row = rows.get(at)
            more = dict(row["set"]) if row else {}
            if more.get("context") == "all":
                more["context"] = list(turn["tags"])
            turn.update({"context": sorted(set(turn["tags"]) - before), "optional": [], "background": [],
                         **{k: turn[k] for k in ("context", "optional", "background") if k in turn}, **more})
            if row:
                new = [f"needed from the message alone: {_names(set(turn['tags']) - set(turn['context']))}"]
                new += [f"only the conversation or the record can tell: {_names(turn['context'])}"] if turn["context"] else []
                new += [f"right but not needed: {_names(turn['optional'])}"] if turn["optional"] else []
                changes.append({"at": at, "previous": f"labels of the sub-agent: exactly {_names(before)}",
                                "new": "; ".join(new) + f". Sections for the background: {_names(turn['tags'])}", "kind": row["kind"], "why": row["why"]})
        at = f"{cid}.s{n}"
        _session(s, rows.get(at), at, changes)
    return gold


def _names(keys):
    return ", ".join(sorted(keys)) or "none"


def _session(s, row, at, changes):
    more, old = (row["set"] if row else {}), {k: s["state"].get(k) for k in ("max_new", "single") if s["state"].get(k)}
    s["observations"] += more.get("more", [])
    event = {k: f"h{n}" for n, keys in enumerate(more.get("events", ()), 1) for k in keys}
    for x in [*s["observations"], *s["events"]]:
        x.setdefault("event", event.get(x["key"], ""))
    split = more.get("facts", {})
    s["facts"] = [{**{k: o[k] for k in ("optional", "contexts", "day_offset", "quote", "turn", "event")}, "from": o["key"], **({"when": o["when"]} if "when" in o else {}), **f}
                  for o in s["observations"] for f in split.get(o["key"], [{"key": o["key"], "text": o["text"]}])]
    s["apart"] = more.get("apart", s["state"].pop("apart", []))
    for k in old:
        del s["state"][k]
    if row or old:
        was = [f"at most {old['max_new']} new entries"] if "max_new" in old else []
        was += [f"{', '.join(old['single'])} stored in exactly one entry"] if "single" in old else []
        needed = [f["key"] for f in s["facts"] if not f["optional"]]
        now = [f"each of {', '.join(needed)} is there once, in one entry or in several that belong together" if needed else "no fact is needed"]
        spare = [f["key"] for f in s["facts"] if f["optional"]]
        now += [f"allowed as well: {', '.join(spare)}"] if spare else []
        now += [f"must not share an entry: {' and '.join(p)}" for p in s["apart"]]
        changes.append({"at": at, "previous": "; ".join(was) or "entries compared one to one with the expected statements", "new": "; ".join(now),
                        "kind": row["kind"] if row else "improved measurement",
                        "why": row["why"] if row else "Version 1 counted stored rows. Version 2 asks whether each fact is there once, wherever it is stored."})


# ---------------------------------------------------------------- validation

def validate(c, base):
    bad = []

    def need(ok, message):
        if not ok:
            bad.append(message)

    seen = set()
    need(set(c.oracle) == set(c.cases), "scripts and answer key do not cover the same cases")
    for cid in c.cases:
        check(c, cid, seen, need)
    for cid in base.cases:
        need(c.cases[cid] == base.cases[cid], f"{cid}: a script of version 1 was changed")
    for name, p in PROFILES.items():
        need(set(p["live"]) <= set(c.cases) and set(p["contracts"]) <= set(CONTRACTS), f"profile {name} names a case that does not exist")
    need(PROFILES["standard"]["live"] == corpus.PROFILES["standard"]["live"], "the standard profile has other cases than version 1")
    covered = {x for case in c.cases.values() for x in case.get("covers", ())}
    need(set(SITUATIONS) <= covered, f"situations without a case: {sorted(set(SITUATIONS) - covered)}")
    need({c.cases[i]["persona"] for i in MENTAL} == set(c.personas), "the Mental State cases leave out a person")
    for r in c.changes:
        need(r["kind"] in KINDS and r["why"] and r["previous"] and r["new"], f"the change at {r['at']} isn't explained")
    return bad


def check(c, cid, seen, need):
    """The rules for one case. `need(ok, message)` collects what is wrong, `seen` the criteria met so far."""
    case, gold = c.cases[cid], c.oracle[cid]
    corpus._validate_case(c.personas[case["persona"]], case, gold, seen, need)
    chosen = set(case["contexts"])
    for n, (s, g) in enumerate(zip(case["sessions"], gold["sessions"]), 1):
        for t, x in enumerate(g["turns"], 1):
            at = f"{cid}.s{n}.t{t}"
            need(set(x["context"]) <= set(x["tags"]), f"{at}: only an expected section can depend on the conversation")
            need(set(x["optional"]) <= chosen and not set(x["optional"]) & set(x["tags"]), f"{at}: an optional section is wrong")
            need(set(x["background"]) <= set(x["optional"]), f"{at}: notes are allowed from a section that isn't")
        keys = [f["key"] for f in g["facts"]]
        need(len(set(keys)) == len(keys), f"{cid}.s{n} uses a fact twice")
        need({k for p in g["apart"] for k in p} <= set(keys), f"{cid}.s{n} keeps unknown facts apart")
        for f in g["facts"]:
            need(f["quote"] in s["turns"][f["turn"] - 1], f"{cid}.s{n}.{f['key']}: its quote is not in the message")


def manifest(c, base, root):
    found = corpus.hashes(root)
    return {"version": VERSION, "base": {"version": base.version, "digest": base.digest}, "clock": c.clock, "zone": c.zone, "changes": len(c.changes),
            "profiles": {k: {**v, **corpus.counts(c, v["live"])} for k, v in PROFILES.items()}, "sha256": found,
            "digest": corpus.digest({"base": base.digest, "clock": c.clock, "zone": c.zone, **found})}


def load(root=ROOT, locked=True):
    base = corpus.load()
    try:
        c = read(root, base)
        bad = validate(c, base)
    except (OSError, KeyError, TypeError, IndexError, json.JSONDecodeError) as e:
        raise CorpusError(f"version 2 of the corpus can't be read: {e!r}") from e
    if bad:
        raise CorpusError("; ".join(bad[:20]) + (f" (and {len(bad) - 20} more)" if len(bad) > 20 else ""))
    now = manifest(c, base, root)
    c.digest = now["digest"]
    if locked:
        try:
            stored = _read(os.path.join(root, "manifest.json"))
        except (OSError, ValueError) as e:
            raise CorpusError("version 2 has no manifest; review it and lock it") from e
        if stored != now:
            raise CorpusError("version 2 changed after it was locked")
    return c


VERSIONS = {"v1": corpus.load, VERSION: load}


def main():
    try:
        c = load(locked="--lock" not in sys.argv)
    except CorpusError as e:
        print(f"Refused: {e}")
        return 2
    if "--lock" in sys.argv:
        with open(os.path.join(ROOT, "manifest.json"), "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(manifest(c, corpus.load(), ROOT), indent=1) + "\n")
    print(f"Corpus {c.version}, {len(c.cases)} live cases, {len(c.changes)} changed expectations, {c.digest[:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
