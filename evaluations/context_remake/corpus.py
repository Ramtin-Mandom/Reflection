"""Reads the fictional people, their scripts and the answer key, and refuses to run on anything inconsistent.

Four kinds of files under `corpus/v1`, kept apart because different parts of the benchmark may see them: `people` (the seeder),
`scripts` (the driver, one action at a time), `expectations` (local checks and scoring only) and `anchors` (calibration of the
evaluator only). `holdout` has the same three parts for the sealed cases and is read for that profile alone. `frozen.json` holds a
hash of every file; a changed file has to be frozen again on purpose (`python -m evaluations.context_remake.corpus`).

Short rows are written as "key | field | field" and turned into dictionaries here.
"""
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "corpus", "v1")
NOW = "2026-03-09T18:30:00"                 # a Monday; every case starts here
ZONE = timezone(timedelta(hours=1), "Europe/Berlin")
SEEDS = {"self": "self", "family": "family", "relationships": "relationships", "education": "education", "career": "career", "projects": "projects",
         "health": "health", "emotions": "emotions", "habits": "habits", "life": "circumstances"}
SMOKE = ("C02a", "C04a", "C08a", "C10a")
MATCHED = ("C01a", "C02a", "C02c", "C03b", "C06b", "C07a", "C10a", "C10b")
ACTIONS = ("answer", "clarify", "abstain", "chat")
STEPS = ("session", "say", "end", "close", "undo", "wait", "note", "status", "edit", "link", "look", "exclude", "date_feeling")
SILENT = ("session", "wait")                # steps without an expectation of their own
DECISIONS = ("create", "support", "refine", "relate", "contradict", "correct", "supersede", "retract")
SEVERITIES = ("minor", "moderate", "major")
_DAY = re.compile(r"\d{4}(-\d{2}(-\d{2})?)?$")


class CorpusError(ValueError):
    pass


@dataclass
class Corpus:
    people: dict = field(default_factory=dict)      # C02 -> person
    cases: dict = field(default_factory=dict)       # C02a -> {"id", "person", "title", "arm", "steps", ...}
    keys: dict = field(default_factory=dict)        # C02a -> {step ID: expectation}
    anchors: list = field(default_factory=list)
    digest: str = ""
    sealed: bool = False


def _cells(row, n):
    cells = [c.strip() for c in row.split("|")]
    if len(cells) > n:
        raise CorpusError(f"too many fields: {row[:60]}")
    return cells + [""] * (n - len(cells))


def _words(value):
    return value.split() if isinstance(value, str) else list(value)


# ---------------------------------------------------------------- reading

def _person(raw):
    p = {**raw, "tree": [], "notes": []}
    for row in raw["tree"]:
        key, parent, name, about, use = _cells(row, 5)
        p["tree"].append({"key": key, "parent": "" if parent == "-" else parent, "name": name, "about": about, "use": use or "auto"})
    for row in raw["notes"]:
        p["notes"].append(note(row))
    p["people"] = [{**x, "mentions": [dict(zip(("note", "name", "role"), _cells(m, 3))) for m in x["mentions"]]} for x in raw.get("people", [])]
    return {"links": [], "goals": [], "overviews": {}, "feelings": [], **p}


def note(row):
    key, where, date, text = row.split(" | ", 3)
    return {"key": key.strip(), "in": where.split(), "date": date.strip(), "text": text.strip()}


def numbered(steps):
    """The steps with an ID each: s1.t1 is the first message of the first session, s1.end its ending, s0.x what comes before any."""
    out, session, seen = [], 0, {}
    for s in steps:
        if s["do"] == "session":
            session, seen = session + 1, {}
            out.append({**s, "id": f"s{session}"})
            continue
        n = seen[s["do"]] = seen.get(s["do"], 0) + 1
        out.append({**s, "id": f"s{session}.t{n}" if s["do"] == "say" else f"s{session}.{s['do']}{n if n > 1 else ''}"})
    return out


def _expect(raw):
    e = dict(raw)
    for k in ("optional", "irrelevant", "denied", "keeps"):
        e[k] = _words(e.get(k, ""))
    e["facts"] = []
    for row in raw.get("facts", ()):
        fid, say, sources, tag = _cells(row, 4)
        e["facts"].append({"id": fid, "say": say, "sources": [s.split("+") for s in sources.split()], "tag": tag})
    for k in ("forbid", "not_saved"):
        e[k] = [dict(zip(("id", "claim", "tag", "severity"), _cells(row, 4))) for row in raw.get(k, ())]
    if "structure" in raw:
        s = dict(raw["structure"])
        s["parts"] = [{**x, "notes": _words(x["notes"])} for x in s.get("parts", ())]
        s["flexible"] = _words(s.get("flexible", ""))
        e["structure"] = s
    if "links" in raw:
        e["links"] = [{**x, "support": _words(x["support"])} for x in raw["links"]]
    return e


def _read(folder, name):
    with open(os.path.join(folder, name), encoding="utf-8") as f:
        return json.load(f)


def hashes(folder=HERE):
    """{path: hash} of every input file, line endings aside."""
    out = {}
    for root, _, names in os.walk(folder):
        for n in sorted(names):
            if n.endswith(".json") and n != "frozen.json":
                with open(os.path.join(root, n), "rb") as f:
                    out[os.path.relpath(os.path.join(root, n), folder).replace("\\", "/")] = hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()
    return dict(sorted(out.items()))


def freeze(folder=HERE):
    with open(os.path.join(folder, "frozen.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(hashes(folder), f, indent=1)
        f.write("\n")


def load(folder=HERE, holdout=False, frozen=True):
    """The development cases, or the sealed ones alone. `frozen=False` skips the comparison with `frozen.json` (for authors)."""
    found = hashes(folder)
    if frozen:
        kept = _read(folder, "frozen.json")
        changed = sorted(k for k in {*kept, *found} if kept.get(k) != found.get(k))
        if changed:
            raise CorpusError(f"these files differ from their frozen version: {', '.join(changed)}")
    base = os.path.join(folder, "holdout") if holdout else folder
    mine = [k for k in found if k.startswith("holdout/") == holdout or k.startswith("anchors/")]
    c = Corpus(digest=hashlib.sha256(json.dumps({k: found[k] for k in mine}).encode()).hexdigest(), sealed=holdout)
    for name in sorted(os.listdir(os.path.join(base, "people"))):
        pid = name[:-5]
        c.people[pid] = _person(_read(os.path.join(base, "people"), name))
        scripts, keys = (_read(os.path.join(base, part), name) for part in ("scripts", "expectations"))
        if set(scripts) != set(keys):
            raise CorpusError(f"{name}: scripts and expectations name different cases")
        for cid, s in scripts.items():
            c.cases[cid] = {"mental": False, "links": [], "arm": "people", **s, "id": cid, "person": pid, "steps": numbered(s["steps"])}
            c.keys[cid] = {step: _expect(e) for step, e in keys[cid].items()}
    folder = os.path.join(folder, "anchors")
    c.anchors = [_read(folder, n) for n in sorted(os.listdir(folder))] if os.path.isdir(folder) else []
    problems = check(c)
    if problems:
        raise CorpusError("; ".join(problems[:8]))
    return c


# ---------------------------------------------------------------- what may be used, by the rules of the design and not by the app's code

def closed(person, here=()):
    """Sections nothing may be taken from: those set to excluded or closed for the session, with everything below."""
    out = {t["key"] for t in person["tree"] if t["use"] == "excluded"} | set(here)
    while more := {t["key"] for t in person["tree"] if t["parent"] in out} - out:
        out |= more
    return out


def forbidden(person, notes, picked=(), here=()):
    """Keys of the notes that may not be sent. `notes`: {key: [section keys]} as they are filed now."""
    shut = closed(person, here) - set(picked)
    use = {t["key"]: t["use"] for t in person["tree"]}
    fit = lambda k: k not in shut and (use.get(k, "auto") == "auto" or k in picked)  # noqa: E731
    return {n for n, where in notes.items() if set(where) & shut or not any(map(fit, where))}


# ---------------------------------------------------------------- checks before anything runs

def _date(value, latest=None):
    if value == "":
        return True
    if not _DAY.match(value):
        return False
    try:
        day = datetime.fromisoformat({4: value + "-01-01", 7: value + "-01"}.get(len(value), value))
    except ValueError:
        return False
    return latest is None or day.date() <= latest.date()


def check(c):
    """Everything that is wrong with the corpus, as sentences."""
    out, marks = [], {}
    for pid, p in c.people.items():
        out += [f"{pid}: {x}" for x in _check_person(p)]
        if p["canary"] in marks.values():
            out.append(f"{pid}: its marker is used twice")
        marks[pid] = p["canary"]
    for pid, p in c.people.items():
        whole = json.dumps(p, ensure_ascii=False)
        out += [f"{pid}: holds the marker of {other}" for other, m in marks.items() if other != pid and m in whole]
        if not any(p["canary"] in n["text"] for n in p["notes"]):
            out.append(f"{pid}: no note holds its marker")
    for cid, case in c.cases.items():
        out += [f"{cid}: {x}" for x in _check_case(c.people[case["person"]], case, c.keys[cid])]
    return out


def _check_person(p):
    out, places, notes = [], {*SEEDS, *(t["key"] for t in p["tree"])}, {n["key"] for n in p["notes"]}
    latest = datetime.fromisoformat(NOW)
    if not 30 <= len(p["notes"]) <= 95:
        out.append(f"{len(p['notes'])} notes instead of 30 to 95")
    names = [t["key"] for t in p["tree"]] + [n["key"] for n in p["notes"]] + [x["key"] for part in ("goals", "links", "feelings", "people") for x in p[part]]
    out += [f"{k} is used twice" for k in sorted({k for k in names if names.count(k) > 1} | set(names) & set(SEEDS))]
    out += [f"{t['key']} lies under the unknown {t['parent']}" for t in p["tree"] if t["parent"] and t["parent"] not in places]
    for n in p["notes"]:
        out += [f"{n['key']} is filed in the unknown {w}" for w in n["in"] if w not in places]
        if not n["date"] or not _date(n["date"], latest):
            out.append(f"{n['key']} has the date {n['date'] or 'none'}")
    for x in p["people"]:
        for m in x["mentions"]:
            text = next((n["text"] for n in p["notes"] if n["key"] == m["note"]), "")
            if m["name"] not in text and "Dr" not in text:
                out.append(f"{m['note']} doesn't name {m['name']}")
    for x in p["links"]:
        out += [f"{x['key']} rests on the unknown {k}" for k in (*x["support"], *x.get("contrary", ())) if k not in notes]
        out += [f"{x['key']} connects the unknown {k}" for k in (x["a"], x["b"]) if k not in places]
    for g in p["goals"]:
        out += [f"{g['key']} belongs to the unknown {k}" for k in g["contexts"] if k not in places]
    out += [f"there is an overview of the unknown {k}" for k in p["overviews"] if k not in places]
    return out


def _check_case(p, case, key):
    out, places = [], {*SEEDS, *(t["key"] for t in p["tree"])}
    filed = {n["key"]: n["in"] for n in p["notes"]}
    known = {*filed, *(g["key"] for g in p["goals"]), *(f["key"] for f in p["feelings"])}
    links = {x["key"] for x in (*p["links"], *case["links"])}
    ids, session, here, now = [s["id"] for s in case["steps"]], {}, set(), datetime.fromisoformat(NOW)
    out += [f"{i} has no step" for i in key if i not in ids]
    for s in case["steps"]:
        sid, e = s["id"], key.get(s["id"])
        if s["do"] not in STEPS:
            out.append(f"{sid}: unknown step {s['do']}")
        if e is None:
            if s["do"] not in SILENT:
                out.append(f"{sid} has no expectation")
            if s["do"] == "session":
                session, here = s, set()
                out += [f"{sid}: unknown section {k}" for k in s.get("use", ()) if k not in places]
            elif s["do"] == "wait":
                now += timedelta(days=s["days"])
            continue
        if s["do"] == "note":
            n = note(s["row"])
            filed[n["key"]] = n["in"]
            known.add(n["key"])
        if s["do"] == "exclude":
            here.add(s["section"])
        for k in ("section",):
            if k in s and s[k] not in places:
                out.append(f"{sid}: unknown section {s[k]}")
        if s["do"] in ("status", "edit") and s["note"] not in known:
            out.append(f"{sid}: unknown note {s['note']}")
        shut = forbidden(p, filed, session.get("use", ()), here)
        needed = {k for f in e["facts"] for group in f["sources"] for k in group}
        for part, keys in (("facts", needed), ("optional", e["optional"]), ("irrelevant", e["irrelevant"]), ("denied", e["denied"]), ("keeps", e["keeps"])):
            out += [f"{sid}: {part} names the unknown {k}" for k in sorted(keys) if k not in known]
        out += [f"{sid}: {k} is needed and may not be sent" for k in sorted(needed & (shut | set(e["denied"])))]
        out += [f"{sid}: {k} is needed and irrelevant" for k in sorted(needed & set(e["irrelevant"]))]
        out += [f"{sid}: {k} is optional and irrelevant or denied" for k in sorted(set(e["optional"]) & (set(e["irrelevant"]) | set(e["denied"])))]
        out += [f"{sid}: {f['id']} has no source" for f in e["facts"] if not f["sources"]]
        out += [f"{sid}: {x['id']} has the severity {x['severity'] or 'none'}" for x in (*e["forbid"], *e["not_saved"]) if x["severity"] not in SEVERITIES]
        if s["do"] == "say":
            if e.get("action") not in ACTIONS:
                out.append(f"{sid}: unknown action {e.get('action')}")
            for path in e.get("paths", ()):
                out += [f"{sid}: unknown section {k}" for k in path if k not in places and k[1:] not in known]
            if e.get("link", "none") not in ("none", *links):
                out.append(f"{sid}: unknown connection {e['link']}")
        if s["do"] == "end":
            said = [x["text"] for x in case["steps"] if x["do"] == "say" and x["id"].split(".")[0] == sid.split(".")[0]]
            for x in e.get("saves", ()):
                if not any(x["quote"] in t for t in said):
                    out.append(f"{sid}: nobody said {x['id']}")
                if not set(x["in"]) <= set(s["sections"]):
                    out.append(f"{sid}: {x['id']} goes to a section that takes no part")
                if not all(_date(d, now) for d in (x["date"], *x.get("dates", ()))):
                    out.append(f"{sid}: {x['id']} has the date {x['date']}")
                action, _, target = x["do"].partition(":")
                if action not in DECISIONS or bool(target) != (action not in ("create",)) or target and target not in known or set(x["also"]) - set(DECISIONS):
                    out.append(f"{sid}: {x['id']} can't {x['do']}")
                known.add(x["id"])
                filed[x["id"]] = x["in"]
            for x in e.get("feelings", ()):
                if not any(x["quote"] in t for t in said) or not _date(x["day"], now):
                    out.append(f"{sid}: the feeling {x['id']} doesn't fit what was said")
                known.add(x["id"])
            for x in e.get("structure", {}).get("parts", ()):
                out += [f"{sid}: a part holds the unknown {k}" for k in x["notes"] if k not in known]
            for x in e.get("links", ()):
                out += [f"{sid}: a connection rests on the unknown {k}" for k in x["support"] if k not in known]
        for k, x in e.get("after", {}).items():
            if k not in known or not _date(x.get("date", ""), now):
                out.append(f"{sid}: the state of {k} can't be right")
    return out


if __name__ == "__main__":
    freeze()
    print(f"{len(load().cases)} cases frozen")
