"""Version 2.1 of the fixtures: version 2 as it is, one check judged by another rubric, and cases of its own in an own profile.

Nothing of version 1 or 2 is changed: people, scripts, answer keys, checks, weights and the standard profile are the same, and both
versions still run. `corpus/v2.1` holds

- `changes.json`: every criterion that is judged differently from version 2, with the reason and what it means for comparisons.
- `scripts` and `oracle`: the cases R01 to R16, in the form of version 2. They cost live calls, so they are only in the profiles
  "extended" and "full". What can be decided without a model is tested in `tests/` instead.

After a reviewed change, run `python -m evaluations.personal_model.corpus_v21 --lock`.
"""
import json
import os
import sys

from evaluations.personal_model import corpus, corpus_v2, grounding
from evaluations.personal_model.corpus import CorpusError, _read

VERSION = "v2.1"
ROOT = os.path.join(corpus.CORPUS_DIR, VERSION)
CASES = [f"R{n:02d}" for n in range(1, 17)]
PROFILES = {**{k: dict(v) for k, v in corpus_v2.PROFILES.items()}, "extended": {"live": CASES, "contracts": ["C08", "C09"], "replicates": 1}}
PROFILES["full"]["live"] = [*corpus_v2.PROFILES["full"]["live"], *CASES]
SITUATIONS = (
    "relative dates across years", "several events with one person", "people who share a name", "a section that was not selected", "topic change",
    "conversation termination", "continuation after a short unrelated message", "intention and completed action", "one fact among many",
    "a broad question that needs several experiences", "missing present status", "similar events on different dates", "recently corrected history",
    "pronoun reference", "support preference", "indirect reference", "improvement after earlier distress", "feelings that change within a day",
    "another person's feeling", "an old note that matters more than new ones", "ambiguous reference that needs a question")
CHANGE_FIELDS = ("criterion", "previous", "new", "why", "affects_scores", "comparable", "runs")


def read(root, base):
    c = corpus.Corpus(VERSION, base.clock, base.personas, dict(base.cases), dict(base.oracle), base.safety, [*base.packets, *grounding.packets()], "",
                      base.zone, PROFILES)
    c.changes = list(base.changes)
    c.method = _read(os.path.join(root, "changes.json"))
    for name in sorted(os.listdir(os.path.join(root, "scripts"))):
        for case in _read(os.path.join(root, "scripts", name)):
            if case["id"] in c.cases:
                raise CorpusError(f"case {case['id']} exists twice")
            c.cases[case["id"]] = {**case, "persona": name[:3]}
        for cid, g in _read(os.path.join(root, "oracle", name)).items():
            c.oracle[cid] = corpus_v2.complete(cid, g, {}, [])
    return c


def validate(c, base):
    bad, seen = [], set()

    def need(ok, message):
        if not ok:
            bad.append(message)
    need(all(c.cases[i] is base.cases[i] and c.oracle[i] is base.oracle[i] for i in base.cases), "a case of version 2 was changed")
    need(sorted(set(c.cases) - set(base.cases)) == CASES == sorted(set(c.oracle) - set(base.oracle)), "scripts and answer key do not hold the cases of version 2.1")
    for cid in CASES:
        corpus_v2.check(c, cid, seen, need)
    need(PROFILES["standard"] == corpus_v2.PROFILES["standard"], "the standard profile differs from version 2")
    covered = {x for i in CASES for x in c.cases[i]["covers"]}
    need(set(SITUATIONS) <= covered, f"situations without a case: {sorted(set(SITUATIONS) - covered)}")
    need(all(set(r) == set(CHANGE_FIELDS) and all(str(v) for v in r.values()) for r in c.method), "a changed criterion isn't fully explained")
    return bad


def manifest(c, base, root):
    found = corpus.hashes(root)
    return {"version": VERSION, "base": {"version": base.version, "digest": base.digest}, "changed_criteria": len(c.method),
            "profiles": {k: {**v, **corpus.counts(c, v["live"])} for k, v in PROFILES.items()}, "sha256": found,
            "digest": corpus.digest({"base": base.digest, **found})}


def load(root=ROOT, locked=True):
    base = corpus_v2.load()
    try:
        c = read(root, base)
        bad = validate(c, base)
    except (OSError, KeyError, TypeError, IndexError, json.JSONDecodeError) as e:
        raise CorpusError(f"version 2.1 of the corpus can't be read: {e!r}") from e
    if bad:
        raise CorpusError("; ".join(bad[:20]))
    now = manifest(c, base, root)
    c.digest = now["digest"]
    if locked and _stored(root) != now:
        raise CorpusError("version 2.1 changed after it was locked, or was never locked")
    return c


def _stored(root):
    try:
        return _read(os.path.join(root, "manifest.json"))
    except (OSError, ValueError):
        return None


VERSIONS = {**corpus_v2.VERSIONS, VERSION: load}


def main():
    try:
        c = load(locked="--lock" not in sys.argv)
    except CorpusError as e:
        print(f"Refused: {e}")
        return 2
    if "--lock" in sys.argv:
        with open(os.path.join(ROOT, "manifest.json"), "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(manifest(c, corpus_v2.load(), ROOT), indent=1) + "\n")
    print(f"Corpus {c.version}, {len(c.cases)} live cases, {len(CASES)} of them new, {len(c.method)} criteria judged differently, {c.digest[:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
