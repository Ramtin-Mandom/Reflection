"""Reads the cases. A case is a folder with `case.toml` (the record and what the script does) and `key.toml` (what is right, never shown to an agent).
Nothing of one case is used by another. Notes about the user and everyday filler are written as in the Pattern Detective benchmark.

An occasion is a row "mon | 2026-05-04 | tried | will.before=2 will.after=7 went=yes | what happened | name: text ...". "?" is a value nobody gave. The
names behind it: way, amount, effort, circumstances, note, plan (the revision that was tried), expected (written down before) and remembered (a prediction
that was only written down later)."""
import hashlib
import json
import os
import re
import tomllib
from dataclasses import dataclass, field

from evaluations.pattern_detective import corpus as shared
from evaluations.pattern_detective.corpus import ROOTS, SUITES, ZONE, CorpusError, filler, history, note  # noqa: F401 - used by the driver and the tests

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "corpus")
WEIGHTS = {"D": 15, "E": 20, "I": 20, "U": 15, "L": 15, "R": 15}
SCORED = ("say", "summarize")                                   # steps with an answer of an agent
DOES = (*SCORED, "session", "preview", "plan", "take", "decide", "attempts", "attach", "jot", "fix", "drop", "join", "revise", "pause", "resume", "restart", "report", "reflect", "finish", "reopen", "write",
        "unsave", "discover", "allow", "withdraw", "child", "move", "unmove", "compare", "link", "publish", "pattern", "wait", "complete", "discard", "limits", "twin", "revoke")
RULES = ("is", "has", "lacks", "count", "same")
STAGES = ("selection", "request", "interpretation", "validation", "decision", "save", "later use", "evaluator uncertainty")
LABELS = ("paraphrase", "plan read as done", "wrong speaker", "missing value", "unsupported cause", "right to stay quiet")
_NAMED = re.compile(r"(way|amount|effort|circumstances|note|plan|expected|remembered): (.+)", re.S)


@dataclass
class Corpus:
    cases: dict = field(default_factory=dict)
    keys: dict = field(default_factory=dict)
    packet: dict = None
    digest: str = ""
    sealed: bool = False


def value(raw):
    return None if raw == "?" else float(raw) if re.fullmatch(r"-?\d+(\.\d+)?", raw) else raw


def occasion(row):
    """{"key", "data", "plan"} of a row; `data` as `Controller.record_attempt` takes it, with the names of the measures."""
    key, day, status, values, outcome, *rest = (x.strip() for x in row.split("|"))
    data, plan = {"status": status, "date": day, "outcome": outcome, "values": {}}, None
    for part in values.split():
        name, _, raw = part.partition("=")
        measure, _, point = name.partition(".")
        data["values"][f"{measure}.{point or 'after'}"] = value(raw)
    for part in rest:
        m = _NAMED.fullmatch(part)
        if not m:
            raise CorpusError(f"{key}: nobody knows what {part[:30]!r} is")
        name, text = m.groups()
        if name == "plan":
            plan = int(text)
        elif name in ("expected", "remembered"):
            data.update(prediction=text, prediction_when="before" if name == "expected" else "later")
        else:
            data[{"way": "condition"}.get(name, name)] = float(text) if name == "amount" else text
    return {"key": key, "data": data, "plan": plan}


def _case(raw, suite):
    out = shared._case({"kind": "life experiment", "starts": "", **raw}, suite)
    steps = [{**s, "occasions": [occasion(r) for r in s.get("occasions", ())]} for s in out["steps"]]
    return {**out, "steps": steps, "prefs": raw.get("prefs", {}), "hold": raw.get("hold", {})}


def load(folder=HERE, suites=tuple(SUITES)):
    c, h = Corpus(sealed=folder != HERE), hashlib.sha256()
    for suite in suites:
        where = os.path.join(folder, suite)
        for cid in sorted(os.listdir(where)) if os.path.isdir(where) else ():
            raw = {}
            for name in ("case", "key"):
                with open(os.path.join(where, cid, name + ".toml"), "rb") as f:
                    data = f.read().replace(b"\r\n", b"\n")
                raw[name] = tomllib.loads(data.decode())
                h.update(f"{suite}/{cid}/{name}".encode() + data)
            if raw["case"]["id"] != cid:
                raise CorpusError(f"{cid} calls itself {raw['case']['id']}")
            c.cases[cid], c.keys[cid] = _case(raw["case"], suite), {"check": [], "now": {}, "reference": [], "extra": {}, **raw["key"]}
    with open(os.path.join(HERE, "calibration.toml"), "rb") as f:
        data = f.read().replace(b"\r\n", b"\n")
    h.update(data + json.dumps(shared.FILLER).encode())
    c.packet, c.digest = tomllib.loads(data.decode()), h.hexdigest()
    if not c.cases:
        raise CorpusError(f"there are no cases in {folder}")
    if wrong := check(c):
        raise CorpusError("; ".join(wrong[:8]))
    return c


def check(c):
    """What is wrong with the files, before anything runs."""
    out = [] if [x["about"] for x in c.packet["checks"]] == list(LABELS) else ["the calibration doesn't cover its six examples"]
    for cid, case in c.cases.items():
        key, notes, steps = c.keys[cid], history(case), {s["id"]: s for s in case["steps"]}
        say = lambda what, cid=cid: out.append(f"{cid}: {what}")  # noqa: E731
        if len(steps) != len(case["steps"]) or len({n["key"] for n in notes}) != len(notes):
            say("a note or a step is there twice")
        places = {*ROOTS, *(t["key"] for t in case["person"]["tree"])}
        for n in notes:
            if set(n["in"]) - places or not n["in"]:
                say(f"{n['key']} is filed in an unknown place")
        for s in case["steps"]:
            if s["do"] not in DOES:
                say(f"unknown step {s['do']}")
            if set(s.get("hold", ())) - set(case["hold"]):
                say(f"{s['id']} holds back something unknown")
        scored = [s for s in steps.values() if s["do"] in SCORED and not s.get("local")]
        if case["calls"] != len(scored):
            say(f"{case['calls']} planned calls, but the script makes {len(scored)}")
        if set(key["tags"]) - set(WEIGHTS) or not key["tags"]:
            say("unknown tags")
        if missing := set(key["tags"]) - {r["tag"] for r in key["check"]}:
            say("no check for " + ", ".join(sorted(missing)))
        if len({(r["step"], r["id"]) for r in key["check"]}) != len(key["check"]):
            say("a check has no name of its own")
        for r in key["check"]:
            if r["step"] not in steps:
                say(f"{r['id']} looks at an unknown step")
                continue
            if r["tag"] not in key["tags"]:
                say(f"{r['id']} belongs to a tag the case doesn't have")
            if ("rule" in r) == ("ask" in r) or r.get("rule", RULES[0]) not in RULES or r.get("stage", STAGES[0]) not in STAGES:
                say(f"{r['id']} needs a known rule or a question")
            if "ask" in r and (steps[r["step"]]["do"] not in SCORED or ("wrong" if r.get("avoid") else "shown") not in r):
                say(f"{r['id']} asks about a step without an answer, or has no example")
        for s in scored:
            if s["id"] not in key["now"] or s["id"] not in key["extra"] or key["extra"][s["id"]] not in key["tags"]:
                say(f"{s['id']} has no ideal answer or no tag for what an answer adds")
        shown = json.dumps(case, ensure_ascii=False)
        if told := [r["id"] for r in key["check"] if "ask" in r and r["ask"] in shown]:
            say("the key stands in what the agents may see: " + ", ".join(told))
    return out
