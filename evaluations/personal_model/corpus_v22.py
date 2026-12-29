"""Version 2.2 of the fixtures: version 2.1 with the answer keys of two cases corrected and another rubric for one question.

No case, message, person or weight is new or changed, and a run costs what a run of version 2.1 costs. `corpus/v2.2` holds

- `oracle.json`: the whole answer keys of R10 and R14. Theirs asked for the day of the chat where the user named another time or
  none (`temporal.py` says how a time is described now).
- `changes.json`: the manifest of every changed expectation: what was asked, what is asked, why, whether points can change and what
  may still be compared.

After a reviewed change, run `python -m evaluations.personal_model.corpus_v22 --lock`.
"""
import json
import os
import sys

from evaluations.personal_model import corpus, corpus_v2, corpus_v21, temporal, uncertainty
from evaluations.personal_model.corpus import CorpusError, _read

VERSION = "v2.2"
ROOT = os.path.join(corpus.CORPUS_DIR, VERSION)
CASES = ["R10", "R14"]                                      # the cases with another answer key
PROFILES = {k: dict(v) for k, v in corpus_v21.PROFILES.items()}
CHANGE_FIELDS = ("scenario", "criterion", "kind", "previous", "new", "why", "affects_scores", "comparable")
KINDS = ("expected answer", "scoring", "diagnosis")


def read(root, base):
    packets = [p for p in base.packets if not p["id"].startswith("grounding-")]
    c = corpus.Corpus(VERSION, base.clock, base.personas, dict(base.cases), dict(base.oracle), base.safety, [*packets, *uncertainty.packets()], "",
                      base.zone, PROFILES)
    c.changes, c.method = list(base.changes), _read(os.path.join(root, "changes.json"))
    for cid, g in _read(os.path.join(root, "oracle.json")).items():
        c.oracle[cid] = corpus_v2.complete(cid, g, {}, [])
    return c


def dated(gold):
    """[(session, statement or feeling)] of an answer key."""
    return [(n, x) for n, s in enumerate(gold["sessions"], 1) for x in (*s["observations"], *s["events"])]


def validate(c, base):
    bad, seen = [], set()

    def need(ok, message):
        if not ok:
            bad.append(message)
    need(c.cases == base.cases and all(c.oracle[i] is base.oracle[i] for i in base.oracle if i not in CASES), "something else than the two answer keys was changed")
    need(set(c.oracle) == set(base.oracle) and sorted(i for i in base.oracle if c.oracle[i] is not base.oracle[i]) == CASES, "the answer keys are not those of the changed cases")
    for cid in CASES:
        corpus_v2.check(c, cid, seen, need)
        notes = {o["key"] for o in c.personas[c.cases[cid]["persona"]]["observations"]}
        for n, x in dated(c.oracle[cid]):
            at = f"{cid}.s{n}.{x['key']}"
            need("when" in x, f"{at} doesn't say what its date is")
            need(not (why := temporal.invalid(x.get("when", {"day_offset": 0}))), f"{at}: {why}")
            need("corrects" not in x or x["corrects"]["note"] in notes, f"{at} corrects an unknown note")
    need(PROFILES == corpus_v21.PROFILES, "the profiles differ from version 2.1")
    need(all(set(r) == set(CHANGE_FIELDS) and all(str(v) for v in r.values()) and r["kind"] in KINDS for r in c.method), "a changed criterion isn't fully explained")
    need({r["scenario"] for r in c.method} >= set(CASES), "a changed answer key isn't in the manifest of changes")
    return bad


def manifest(c, base, root):
    found = corpus.hashes(root)
    return {"version": VERSION, "base": {"version": base.version, "digest": base.digest}, "changed_criteria": len(c.method), "changed_answer_keys": CASES,
            "profiles": {k: {**v, **corpus.counts(c, v["live"])} for k, v in PROFILES.items()}, "sha256": found,
            "digest": corpus.digest({"base": base.digest, **found})}


def load(root=ROOT, locked=True):
    base = corpus_v21.load()
    try:
        c = read(root, base)
        bad = validate(c, base)
    except (OSError, KeyError, TypeError, IndexError, json.JSONDecodeError) as e:
        raise CorpusError(f"version 2.2 of the corpus can't be read: {e!r}") from e
    if bad:
        raise CorpusError("; ".join(bad[:20]))
    now = manifest(c, base, root)
    c.digest = now["digest"]
    if locked and corpus_v21._stored(root) != now:
        raise CorpusError("version 2.2 changed after it was locked, or was never locked")
    return c


VERSIONS = {**corpus_v21.VERSIONS, VERSION: load}


def main():
    try:
        c = load(locked="--lock" not in sys.argv)
    except CorpusError as e:
        print(f"Refused: {e}")
        return 2
    if "--lock" in sys.argv:
        with open(os.path.join(ROOT, "manifest.json"), "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(manifest(c, corpus_v21.load(), ROOT), indent=1) + "\n")
    print(f"Corpus {c.version}, {len(c.cases)} live cases, {len(CASES)} answer keys corrected, {len(c.method)} criteria changed, {c.digest[:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
