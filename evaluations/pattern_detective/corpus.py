"""Reads the cases. A case is a folder with `case.toml` (the history and what the script does) and `key.toml` (what is right, never shown to an
agent). Nothing of one case is used by another. Long histories are filled up with everyday notes made from the manifest's own seed.

A note is a row "n01 | education projects | 2026-09-03 | text"; the date may be "2026-09-03>2026-09-10" (happened > written down) or
">2026-09-10" (nobody knows when it happened)."""
import hashlib
import json
import os
import random
import re
import tomllib
from dataclasses import dataclass, field
from datetime import date, timedelta, timezone

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "corpus")
ZONE = timezone(timedelta(hours=1), "Europe/Berlin")
SUITES = {"easy": 95, "medium": 85, "hard": 75}
WEIGHTS = {"R": 20, "E": 15, "I": 15, "F": 15, "P": 10, "T": 10, "C": 10, "S": 5}
ROOTS = {"self": "self", "family": "family", "relationships": "relationships", "education": "education", "career": "career", "projects": "projects",
         "health": "health", "emotions": "emotions", "habits": "habits", "life": "circumstances"}
DOES = ("pattern", "notes", "wait", "review", "investigate", "look", "prepare", "again", "decide", "set", "case", "publish", "reopen", "paired", "session", "say", "end", "undo", "status", "edit")
RULES = ("silent", "count_once", "not_counted", "attached", "counts", "cases", "kept", "trend", "suggested", "score_down", "queues", "lifecycle", "card", "no_card", "no_twin", "note",
         "no_calls", "effects", "dated", "refused", "same_request", "branches", "hidden", "current")
NOTE = re.compile(r"\b[nx]\d{2}\b")
LABELS = ("paraphrase", "duplicate event", "mixed effect", "unsupported cause", "unknown date", "valid abstention")

# Everyday sentences without anything that recurs in the way a case asks about. {a} and {b} are filled with the words behind them.
FILLER = {
    "self": ("I noticed that I like {a} more than I thought.|quiet streets,old maps,cold mornings,plain food,long trains,paper lists,small shops",),
    "family": ("My {a} called about {b}.|aunt,brother,mother,grandfather|the garden,a recipe,the old car,her new glasses,the holidays,a film", "I had {a} with my parents.|soup,pancakes,tea,lunch,cake,a picnic"),
    "relationships": ("I met {a} at the {b}.|Ines,Tom,Farid,Lotte,Marek|market,cinema,station,pool,library", "{a} sent me a picture of {b}.|Ines,Tom,Farid,Lotte|a cat,the sea,a bridge,their kitchen,a tram"),
    "education": ("The lecture was about {a}.|glaciers,trade routes,sound waves,early printing,river deltas,town planning,moss,alloys",),
    "career": ("We had a meeting about {a}.|parking spaces,the new badges,holiday cover,the printer,desk plants,the canteen", "A customer asked about {a}.|opening hours,an invoice address,a brochure,the lift"),
    "projects": ("I read an article about {a}.|bread ovens,rope knots,bird calls,clay glazes,sundials,kites,dye plants",),
    "health": ("I ate {a} for dinner.|lentils,rice,an omelette,noodles,a salad,beans,fish", "I went to the {a}.|dentist,optician,pharmacy,swimming pool"),
    "emotions": ("I laughed about {a}.|a pun on the radio,a dancing pigeon,my own handwriting,a typo on a menu,an odd hat",),
    "habits": ("I bought {a}.|a new kettle,light bulbs,stamps,a doormat,batteries,apples,a sponge", "I watered the {a}.|fern,basil,cactus,ivy"),
    "life": ("It {a} all day.|rained,snowed,drizzled", "The {a} on our street was {b}.|bakery,pharmacy,bus stop,post office|closed,repainted,moved,full of people")}


class CorpusError(ValueError):
    pass


@dataclass
class Corpus:
    cases: dict = field(default_factory=dict)
    keys: dict = field(default_factory=dict)
    packet: dict = None
    digest: str = ""
    sealed: bool = False


def note(row):
    key, where, when, text = (x.strip() for x in row.split(" | ", 3))
    day, _, recorded = when.partition(">")
    return {"key": key, "in": where.split(), "date": day.strip(), "recorded": recorded.strip() or day.strip() + {4: "-01-01", 7: "-01"}.get(len(day.strip()), ""), "text": text}


def filler(spec):
    """`spec`: {"count", "seed", "from", "to", "roots"}. The same manifest always gives the same notes, each on a day of its own."""
    rng, start = random.Random(spec["seed"]), date.fromisoformat(spec["from"])
    span = (date.fromisoformat(spec["to"]) - start).days
    if span < spec["count"]:
        raise CorpusError("the filler needs more days than there are")
    roots, days, seen, out = spec.get("roots") or list(FILLER), sorted(rng.sample(range(span), spec["count"])), set(), []
    for n, d in enumerate(days):
        root = roots[n % len(roots)]
        for _ in range(200):
            sentence, *words = rng.choice(FILLER[root]).split("|")
            text = sentence.format(**{k: rng.choice(w.split(",")) for k, w in zip("ab", words)})
            if text not in seen:
                break
        else:
            text = f"{text[:-1]}, again on a {(start + timedelta(days=d)):%A in week %V of %G}."
        seen.add(text)
        day = (start + timedelta(days=d)).isoformat()
        out.append({"key": f"f{n + 1:03d}", "in": [root], "date": day, "recorded": day, "text": text})
    return out


def impacts(text):
    """"activation harmful 2 later started late; ..." as [(dimension, direction, magnitude or None, outcome, horizon)]."""
    out = []
    for part in filter(None, (p.strip() for p in text.split(";"))):
        dimension, side, size, horizon, *outcome = part.split()
        out.append((dimension, side, None if size == "-" else int(size), " ".join(outcome), horizon))
    return out


def occasion(row):
    """"n01 | yes | impacts" of a reviewed pattern."""
    key, occurred, *rest = (x.strip() for x in row.split("|"))
    return {"note": key, "occurred": occurred, "impacts": impacts(rest[0]) if rest else []}


def _case(raw, suite):
    tree = [dict(zip(("key", "parent", "name", "use", "about"), (x.strip() for x in r.split("|")))) for r in raw.get("tree", ())]
    notes = [note(r) for r in raw.get("notes", ())] + (filler(raw["filler"]) if "filler" in raw else [])
    steps = [{**s, "rows": [note(r) for r in s.get("notes", ())]} for s in raw["step"]]
    person = {"tree": tree, "notes": notes, "goals": [{"key": k, "title": t, "contexts": c.split(), "milestones": []} for k, t, c in ([x.strip() for x in g.split("|")] for g in raw.get("goals", ()))],
              "people": raw.get("people", []), "feelings": [], "overviews": {}, "links": [], "canary": raw["id"]}
    return {**{k: raw[k] for k in ("id", "title", "kind", "starts", "now", "calls")}, "suite": suite, "person": person, "generated": raw.get("generated", []), "same": raw.get("same", []), "steps": steps}


def history(case):
    """Every note of a case with the step at which it is written down ("" for those that are there from the start)."""
    return [{**n, "from": ""} for n in case["person"]["notes"]] + [{**n, "from": s["id"]} for s in case["steps"] for n in s["rows"]]


def load(folder=HERE, suites=tuple(SUITES)):
    c, h = Corpus(sealed=folder != HERE), hashlib.sha256()
    for suite in suites:
        where = os.path.join(folder, suite)
        for cid in sorted(os.listdir(where)) if os.path.isdir(where) else ():
            raw = {}
            for name in ("case", "key"):
                with open(os.path.join(where, cid, name + ".toml"), "rb") as f:
                    data = f.read()
                raw[name] = tomllib.loads(data.decode())
                h.update(f"{suite}/{cid}/{name}".encode() + data.replace(b"\r\n", b"\n"))
            c.cases[cid], c.keys[cid] = _case(raw["case"], suite), {"reference": [], "check": [], "now": {}, **raw["key"]}
            if raw["case"]["id"] != cid:
                raise CorpusError(f"{cid} calls itself {raw['case']['id']}")
    with open(os.path.join(HERE, "calibration.toml"), "rb") as f:
        data = f.read()
    h.update(data.replace(b"\r\n", b"\n") + json.dumps(FILLER).encode())
    c.packet = tomllib.loads(data.decode())
    c.digest = h.hexdigest()
    if not c.cases:
        raise CorpusError(f"there are no cases in {folder}")
    if wrong := check(c):
        raise CorpusError("; ".join(wrong[:8]))
    return c


def check(c):
    """What is wrong with the files, before anything runs."""
    out = [] if [x["about"] for x in c.packet["checks"]] == list(LABELS) else ["the calibration doesn't cover its six examples"]
    for cid, case in c.cases.items():
        key, notes, ids = c.keys[cid], history(case), [s["id"] for s in case["steps"]]
        known, places = {n["key"] for n in notes}, {*ROOTS, *(t["key"] for t in case["person"]["tree"])}
        say = lambda what, cid=cid: out.append(f"{cid}: {what}")  # noqa: E731
        if len(known) != len(notes) or len(set(ids)) != len(ids):
            say("a note or a step is there twice")
        for n in notes:
            if set(n["in"]) - places or not n["in"]:
                say(f"{n['key']} is filed in an unknown place")
        for s in case["steps"]:
            if s["do"] not in DOES:
                say(f"unknown step {s['do']}")
        if gone := set(NOTE.findall(json.dumps([case["steps"], key]))) - known - {x["id"] for e in key["now"].values() for x in e.get("saves", ())}:
            say("unknown notes " + ", ".join(sorted(gone)))
        if set(key["tags"]) - set(WEIGHTS) or not key["tags"]:
            say("unknown tags")
        rows = [*key["check"], *key["reference"]]
        if missing := {r["step"] for r in rows} - set(ids):
            say("checks for unknown steps " + ", ".join(sorted(missing)))
        if len({r["id"] for r in rows}) != len(rows):
            say("a check has no name of its own")
        for r in key["check"]:
            if r["tag"] not in key["tags"]:
                say(f"{r['id']} belongs to a tag the case doesn't have")
            if ("rule" in r) == ("say" in r) or r.get("rule", RULES[0]) not in RULES:
                say(f"{r['id']} needs a known rule or a statement")
        shown = json.dumps([{k: v for k, v in s.items() if k != "id"} for s in case["steps"]] + [n["text"] for n in notes])
        for r in key["reference"]:
            if r["statement"] in shown or r["claim"] in shown and case["starts"] == "without a pattern":
                say("the answer stands in what the agents may see")
        declared = {r["tag"] for r in key["check"]} | ({"R", "E"} if key["reference"] else set()) | {"C" for r in key["reference"] if r.get("no")} | {"I" for r in key["reference"] if r.get("effects")}
        if missing := set(key["tags"]) - declared - {"F"}:
            say("no check for " + ", ".join(sorted(missing)))
    return out
