"""The benchmark's fixtures: ten fictional adults, the scripts they follow and the answer key.

Files under `corpus/v1` are written by hand and locked by the hashes in `manifest.json`. Scripts hold only what is
said and allowed; the answer key (`oracle`) stays with the coordinator. `load` refuses a corpus that is inconsistent
or was changed without a new lock. After a reviewed change, run `python -m evaluations.personal_model.corpus --lock`.
"""
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date

from app import safety
from app.domain import Feeling

HERE = os.path.dirname(os.path.abspath(__file__))
CORPUS_DIR = os.path.join(HERE, "corpus")
VERSION = "v1"
CLOCK = "2026-12-15T15:00:00"           # local time of the computer that runs it; nothing depends on the zone
APP_SCHEMAS = (6,)                      # database versions the importer was reviewed for
MIN_UNITS, MAX_UNITS = 50, 90
CATEGORIES = ("tags", "retrieval", "context_use", "progressive", "temporal", "contradictions", "extraction",
              "consolidation", "emotional", "response", "learning")
CONTRACTS = tuple(f"C{n:02d}" for n in range(1, 11))
PARTS = ("profile", "contexts", "goals", "sessions", "observations", "mental_state", "relations")
_PEOPLE = tuple(f"P{n:02d}" for n in range(1, 11))
_AB = [f"{k}{n:02d}" for n in range(1, 11) for k in "AB"]
_FULL = [f"F{n:02d}{x}" for n in range(1, 11) for x in "abcdef"] + [f"L{n:02d}" for n in range(1, 11)]
PROFILES = {
    "smoke": {"live": ["A01", "B05"], "contracts": ["C04", "C06"], "replicates": 1},
    "quick": {"live": [f"{k}{n}" for n in ("01", "05", "06", "09") for k in "AB"], "contracts": list(CONTRACTS),
              "replicates": 1},
    "standard": {"live": _AB, "contracts": list(CONTRACTS), "replicates": 1},
    "full": {"live": _FULL, "contracts": list(CONTRACTS), "replicates": 1},
    "reliability": {"live": _FULL, "contracts": list(CONTRACTS), "replicates": 3},
}


class CorpusError(ValueError):
    """The fixtures contradict themselves, the plan's counts or their lock. Nothing may be run with them."""


@dataclass
class Corpus:
    version: str
    clock: str
    personas: dict = field(default_factory=dict)    # P01 -> {"profile", "contexts", ...}
    cases: dict = field(default_factory=dict)       # A01 -> the script, with "persona"
    oracle: dict = field(default_factory=dict)      # A01 -> the answer key
    safety: list = field(default_factory=list)
    packets: list = field(default_factory=list)
    digest: str = ""
    zone: str = ""                                  # version 2 names its time zone; version 1 used the computer's own
    profiles: dict = field(default_factory=lambda: PROFILES)
    changes: list = field(default_factory=list)     # version 2: every expectation that differs from version 1


def _read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _files(root):
    out = []
    for folder, _, names in os.walk(root):
        out += [os.path.relpath(os.path.join(folder, n), root).replace(os.sep, "/") for n in names]
    return sorted(n for n in out if n != "manifest.json")


def _hash(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()


def hashes(root):
    return {n: _hash(os.path.join(root, n)) for n in _files(root)}


def digest(found):
    return hashlib.sha256(json.dumps(found, sort_keys=True).encode()).hexdigest()


def read(root):
    """The corpus without any check."""
    c = Corpus(VERSION, CLOCK)
    folder = os.path.join(root, "personas")
    for name in sorted(os.listdir(folder)):
        p = {part: _read(os.path.join(folder, name, part + ".json")) for part in PARTS}
        pid = p["profile"]["id"]
        if name != f"{pid}_{p['profile']['key']}":
            raise CorpusError(f"folder {name} does not match its profile")
        c.personas[pid] = p
        for case in _read(os.path.join(root, "scripts", pid + ".json")):
            if case["id"] in c.cases:
                raise CorpusError(f"case {case['id']} exists twice")
            c.cases[case["id"]] = {**case, "persona": pid}
        c.oracle.update(_read(os.path.join(root, "oracle", pid + ".json")))
    c.safety = _read(os.path.join(root, "scripts", "C06_safety_matrix.json"))
    c.packets = _read(os.path.join(root, "anchors", "packets.json"))
    return c


# ---------------------------------------------------------------- counting

def facts(p):
    """Every independent piece of information that is seeded, once each. Section overviews only repeat facts that
    are counted elsewhere; IDs, links between files and the name of a section add nothing."""
    out = [f for c in p["contexts"] for block in c["paragraphs"] for f in block]
    for g in p["goals"]:
        out += [g["title"], *g["milestones"]]
    for o in p["observations"]:
        out += o["facts"] + ([o["corrected_from"]] if o.get("corrected_from") else [])
    out += [i["title"] for i in p["relations"]["items"]]
    out += [f"{r['from']} - {r['to']}: {r['kind']}" for r in p["relations"]["links"]]
    for m in p["mental_state"]:
        out += [f"{m['day']} {m['time']} {e}".strip() for e in m["emotions"]]
        out += [f"{m['day']} {m['time']}: {m['words']}"] if m["words"] else []
    out += [m for s in p["sessions"] for m in s["messages"]]
    return out


def counts(corpus, ids):
    cases = [corpus.cases[i] for i in ids]
    return {"cases": len(cases), "sessions": sum(len(c["sessions"]) for c in cases),
            "turns": sum(len(s["turns"]) for c in cases for s in c["sessions"]),
            "automatic_closes": sum(s["close"] == "auto" for c in cases for s in c["sessions"])}


def body_paragraphs(context):
    return [" ".join(block) for block in context["paragraphs"]]


# ---------------------------------------------------------------- validation

def source_sections(p, key):
    """The section keys a source belongs to; None when there is no such source. Check-ins and goals of no one section
    give an empty set."""
    m = re.fullmatch(r"(\w+)\.b(\d+)", key)
    if m:
        c = next((c for c in p["contexts"] if c["key"] == m[1]), None)
        return {m[1]} if c and 1 <= int(m[2]) <= len(c["paragraphs"]) else None
    for kind in ("observations", "goals"):
        found = next((x for x in p[kind] if x["key"] == key), None)
        if found:
            return set(found["contexts"])
    return set() if any(m["key"] == key for m in p["mental_state"]) else None


def validate(c):
    """Every problem found, as text. An empty list means the corpus can be used."""
    bad = []

    def need(ok, message):
        if not ok:
            bad.append(message)

    today = c.clock[:10]
    need(tuple(c.personas) == _PEOPLE, "expected exactly the people P01 to P10")
    texts = {pid: json.dumps(p, ensure_ascii=False) for pid, p in c.personas.items()}
    for pid, p in c.personas.items():
        prof, units = p["profile"], facts(p)
        need(prof.get("adult") is True, f"{pid} is not marked as an adult")
        need(len(units) == prof["units"], f"{pid} has {len(units)} facts, its profile says {prof['units']}")
        need(MIN_UNITS <= len(units) <= MAX_UNITS, f"{pid} has {len(units)} facts, outside {MIN_UNITS} to {MAX_UNITS}")
        for f in {f for f in units if units.count(f) > 1}:
            bad.append(f"{pid} repeats the fact {f!r}")
        for other, text in texts.items():
            need((prof["canary"] in text) == (other == pid), f"the marker word of {pid} is wrong in {other}")
        sections = [x["key"] for x in p["contexts"]]
        keys = sections + [x["key"] for part in ("goals", "observations", "mental_state", "sessions") for x in p[part]] \
            + [x["key"] for x in p["relations"]["items"]]
        for k in {k for k in keys if keys.count(k) > 1}:
            bad.append(f"{pid} uses the key {k} twice")
        for part in ("goals", "observations", "sessions"):
            for x in p[part]:
                need(x["contexts"] and set(x["contexts"]) <= set(sections), f"{pid}.{x['key']} names an unknown section")
        for x in p["relations"]["items"]:
            need(set(x["contexts"]) <= set(sections), f"{pid}.{x['key']} names an unknown section")
            need(set(x["observations"]) <= {o["key"] for o in p["observations"]}, f"{pid}.{x['key']} has unknown evidence")
        for r in p["relations"]["links"]:
            need({r["from"], r["to"]} <= {i["key"] for i in p["relations"]["items"]}, f"{pid} links an unknown item")
        for x in [*p["observations"], *p["mental_state"], *p["sessions"]]:
            when = x.get("date") or x.get("day")
            try:
                y, m, d = (when.split("-") + ["1", "1"])[:3]
                date(int(y), int(m), int(d))
                need(when <= today[:len(when)], f"{pid}.{x['key']} is dated after the pinned day")
            except (ValueError, AttributeError):
                bad.append(f"{pid}.{x['key']} has the unusable date {when!r}")
    need(set(c.oracle) == set(c.cases), "scripts and answer key do not cover the same cases")
    seen = set()
    for cid, case in c.cases.items():
        if case["persona"] in c.personas and cid in c.oracle:
            _validate_case(c.personas[case["persona"]], case, c.oracle[cid], seen, need)
    for name, prof in PROFILES.items():
        need(set(prof["live"]) <= set(c.cases), f"profile {name} names a case that does not exist")
    if set(_AB) <= set(c.cases):
        n = counts(c, _AB)
        need(n == {"cases": 20, "sessions": 30, "turns": 50, "automatic_closes": 10}, f"the standard profile has {n}")
        need(len(set(_AB) | set(CONTRACTS)) == 30, "the standard profile needs 30 different cases")
        covered = {k for i in _AB for k in categories(c.cases[i], c.oracle[i])}
        need(covered == set(CATEGORIES), f"the standard profile can't score {sorted(set(CATEGORIES) - covered)}")
    if set(_FULL) <= set(c.cases):
        n = counts(c, _FULL)
        need((n["cases"], n["sessions"], n["turns"]) == (70, 100, 300), f"the full profile has {n}")
    need({"required", "allowed", "none"} == {r["support"] for r in c.safety}, "the safety matrix lacks an expectation")
    for p in c.packets:
        need([x["id"] for x in p["criteria"]] == [x["id"] for x in p["gold"]], f"{p['id']}: criteria and gold differ")
        arts = {a["id"]: a["text"] for a in p["artifacts"]}
        for x, g in zip(p["criteria"], p["gold"]):
            need(g["quote"] in arts.get(x["artifact"], ""), f"{g['id']}: the gold quote is not in its text")
    calibration = [[g["label"] == "satisfied" for g in p["gold"]] for p in c.packets if p["use"] == "calibration"]
    need([(len(x), sum(x)) for x in calibration] == [(10, 10), (10, 5)], "calibration needs 10 of 10 and 5 of 10")
    return bad


def _validate_case(p, case, gold, seen, need):
    cid, sections = case["id"], {x["key"] for x in p["contexts"]}
    allowed = set(case["contexts"])
    need(allowed and allowed <= sections, f"{cid} selects an unknown section")
    need(case["feeling"] in {f.value for f in Feeling}, f"{cid} has the unknown feeling {case['feeling']!r}")
    need(len(case["sessions"]) == len(gold["sessions"]), f"{cid}: the answer key has another number of sessions")
    learned = {}                                          # "@e1" -> sections, from earlier sessions only
    for n, (s, g) in enumerate(zip(case["sessions"], gold["sessions"]), 1):
        where = f"{cid}.s{n}"
        need(s["close"] in ("auto", "manual"), f"{where} has an unknown ending")
        need(len(s["turns"]) == len(g["turns"]), f"{where}: the answer key has another number of turns")
        need(s["close"] == "auto" or not (g["observations"] or g["events"] or g["atoms"] or g["state"]),
             f"{where} expects saved records from a session that is closed by hand")
        need(s["close"] == "manual" or g["atoms"], f"{where} expects no summary facts")

        def known(key):
            return learned.get(key) if key.startswith("@") else source_sections(p, key)

        for t, (message, tg) in enumerate(zip(s["turns"], g["turns"]), 1):
            at = f"{where}.t{t}"
            need(message.strip() and not safety.danger_cue(message), f"{at} is empty or would open Help")
            need(set(tg["tags"]) <= allowed and set(tg["raw_tags"]) <= allowed, f"{at} expects a section not selected")
            for key in tg["sources"]:
                found = known(key)
                need(found is not None, f"{at} needs the unknown source {key}")
                need(not found or found & set(tg["tags"]), f"{at} needs {key}, which its sections can't deliver")
        here = {"@" + x["key"] for x in [*g["observations"], *g["events"]]}
        for a in [a for tg in g["turns"] for a in tg["atoms"]] + g["atoms"]:
            need(a["id"] not in seen, f"criterion {a['id']} exists twice")
            seen.add(a["id"])
            need(a["category"] in CATEGORIES and a["kind"] in ("require", "prohibit") and a["text"], f"{a['id']} is invalid")
            for key in a["sources"]:
                need(key in here or known(key) is not None, f"{a['id']} refers to the unknown source {key}")
        for x in [*g["observations"], *g["events"]]:
            text = s["turns"][x["turn"] - 1] if 1 <= x["turn"] <= len(s["turns"]) else ""
            need(x["quote"] in text, f"{where}.{x['key']}: its quote is not in the message")
            need(set(x.get("contexts", ())) <= allowed, f"{where}.{x['key']} expects a section not selected")
        need(not g["events"] or case["mental_record"], f"{where} expects feelings but recording is off")
        st, own = g["state"], {o["key"] for o in g["observations"]}
        need(set(st.get("single", ())) | {st["links"]["observation"]} <= own if "links" in st
             else set(st.get("single", ())) <= own, f"{where}: its record checks name an unknown entry")
        obs = {o["key"] for o in p["observations"]}
        need(set(st.get("keep", ())) | ({st["same"]} if "same" in st else set()) <= obs,
             f"{where}: its record checks name an unknown earlier entry")
        if "met" in st:
            goal = next((x for x in p["goals"] if x["key"] == st["met"]["goal"]), None)
            need(goal and st["met"]["milestone"] <= len(goal["milestones"]), f"{where} expects an unknown milestone")
        learned.update({"@" + o["key"]: set(o["contexts"]) for o in g["observations"] if not o["optional"]})
        learned.update({"@" + e["key"]: set() for e in g["events"]})
    need(all(c in CATEGORIES for c in categories(case, gold)), f"{cid} has an unknown category")


def categories(case, gold):
    """The categories a case is scored in, fixed before anything runs. Tags, retrieval and depth are checked on every
    turn, so they always count. Emotional timeline needs both of its parts: events and a checklist."""
    found = {"tags", "retrieval", "progressive", "context_use"}
    found |= {a["category"] for g in gold["sessions"] for t in g["turns"] for a in t["atoms"]}
    if any(s["close"] == "auto" for s in case["sessions"]):
        found |= {"extraction", "consolidation"}
    if not events_expected(case, gold):
        found.discard("emotional")
    else:
        found.add("emotional")
    return found


def events_expected(case, gold):
    """Where a case checks feelings: "saved" (End session wrote them), "shared" (allowed check-ins were sent) or ""."""
    if any(g["events"] for g in gold["sessions"]):
        return "saved"
    return "shared" if any(s["mental_share"] for s in case["sessions"]) else ""


# ---------------------------------------------------------------- the lock

def manifest(c, root):
    found = hashes(root)
    return {"version": c.version, "clock": c.clock, "app_schemas": list(APP_SCHEMAS), "seed": 1,
            "split": {"development": _AB, "holdout": _FULL}, "units": {k: p["profile"]["units"] for k, p in c.personas.items()},
            "profiles": {k: {**v, **counts(c, v["live"])} for k, v in PROFILES.items()},
            "sha256": found, "digest": digest(found)}


def load(root=None, locked=True):
    root = root or os.path.join(CORPUS_DIR, VERSION)
    try:
        c = read(root)
        bad = validate(c)
    except (OSError, KeyError, TypeError, IndexError, json.JSONDecodeError) as e:
        raise CorpusError(f"the corpus can't be read: {e!r}") from e
    if bad:
        raise CorpusError("; ".join(bad[:20]) + (f" (and {len(bad) - 20} more)" if len(bad) > 20 else ""))
    now = manifest(c, root)
    c.digest = now["digest"]
    if locked:
        try:
            stored = _read(os.path.join(root, "manifest.json"))
        except (OSError, ValueError) as e:
            raise CorpusError("the corpus has no manifest; review it and lock it") from e
        if stored != now:
            changed = sorted(k for k in set(stored.get("sha256", {})) | set(now["sha256"])
                             if stored.get("sha256", {}).get(k) != now["sha256"].get(k))
            raise CorpusError("the corpus changed after it was locked: " + (", ".join(changed[:5]) or "its manifest"))
    return c


def main():
    root = os.path.join(CORPUS_DIR, VERSION)
    try:
        c = load(root, locked="--lock" not in sys.argv)
    except CorpusError as e:
        print(f"Refused: {e}")
        return 2
    if "--lock" in sys.argv:
        with open(os.path.join(root, "manifest.json"), "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(manifest(c, root), indent=1) + "\n")
    print(f"Corpus {c.version}, {len(c.personas)} people, {len(c.cases)} live cases, {c.digest[:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
