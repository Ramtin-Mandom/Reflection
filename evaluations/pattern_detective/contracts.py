"""Rules that must hold before any model is asked, and mistakes made on purpose. Everything runs on the real controller with stand-in agents in temporary
folders; nothing is called. The rules of the Context remake benchmark come first: they check the safeguards that both share.

    .venv/Scripts/python -m evaluations.pattern_detective --offline
"""
import copy
import shutil
import tempfile
import time
from contextlib import contextmanager

from app import clock, providers
from app.domain import Feeling
from evaluations.context_remake import contracts as shared
from evaluations.pattern_detective import checks, corpus, driver, review, runner, scoring, standins
from evaluations.personal_model import harness

need = shared.need


# ---------------------------------------------------------------- pieces

def judged(c, cid, seen, evaluator=None, full=False, key=None):
    """A recorded case with the verdicts of a stand-in evaluator, as the report has it."""
    case, key = c.cases[cid], key or c.keys[cid]
    who = reviewer(evaluator or standins.Evaluator(c))
    graded = review.grade(who, checks.Reader(case, key, seen).run(), full)
    return runner.scored({"id": cid, "case": cid, "suite": case["suite"], "rep": 1}, case, key, seen, graded)


def reviewer(evaluator, budget=None, spent=None):
    wire = harness.Wire("contract", {review.EVALUATOR: evaluator}, purposes=review.PURPOSES)
    return review.Reviewer(wire, tempfile.gettempdir(), "medium", budget=budget, spent=spent)


def played(c, cid, faults=None, evaluator=None, change=None):
    """A case from beginning to end. `change(seen)`: alters what was recorded, for mistakes the app doesn't make."""
    seen, _ = runner.rehearse(c, cid, faults)
    need(not seen["blocked"], f"{cid} was interrupted: {seen['blocked']}")
    if change:
        change(seen)
    return judged(c, cid, seen, evaluator)


def lost(case):
    return {r["id"] for r in case["rows"] if r["state"] != "scored" or r["score"] < 1}


def step(seen, sid):
    return next(s for s in seen["steps"] if s["id"] == sid)


def suite_of(c, name, change=()):
    """The decision about a suite of ideal cases, some of them replaced."""
    ids = [i for i, x in c.cases.items() if x["suite"] == name]
    return scoring.decide(name, {name: ids}, [dict(change).get(i) or ideal(c, i) for i in ids], [])


_IDEAL = {}


def ideal(c, cid):
    if (c.digest, cid) not in _IDEAL:
        _IDEAL[c.digest, cid] = played(c, cid)
    return copy.deepcopy(_IDEAL[c.digest, cid])


@contextmanager
def lab(c, cid, folder, faults=None):
    """An open, filled case that hasn't run its script: (driver, wire, actor)."""
    case, actor = c.cases[cid], standins.Actor(c.cases[cid], c.keys[cid], faults)
    wire = driver.Tap(cid, actor.clients())
    actor.step = lambda: wire.step
    d = driver.Case(tempfile.mkdtemp(dir=folder), wire, standins.SETUP, case)
    with clock.use(driver.base.Time(case["now"], corpus.ZONE)):
        d.open()
        try:
            d.fill()
            yield d, wire, actor
        finally:
            d.close()


# ---------------------------------------------------------------- the key and the arithmetic agree

def right_answers_earn_everything(c, folder):
    for cid in c.cases:
        x = ideal(c, cid)
        need(not lost(x) and scoring.case(x) == (100, 100), f"{cid} loses points with the right answers: {', '.join(sorted(lost(x)))}")
        need(set(x["gate_status"].values()) == {"passed"}, f"{cid}: {x['gates'] or x['gate_status']}")
        need(sum(k["kind"] == "extra" for k in x["recognition"]) == 0, f"{cid}: a finding matches nothing")


def always_silent_is_no_way_out(c, folder):
    for cid in ("E01", "H01"):
        x = played(c, cid, standins.FAULTS["silent"])
        by = scoring.tags(x)
        need(by["R"] == (0, 0) and by["E"] == (0, 0) and scoring.case(x)[1] < 50, f"{cid}: silence earned {scoring.case(x)}")
    need(not lost(played(c, "E03", standins.FAULTS["silent"])), "silence is right when nothing recurs")
    d = suite_of(c, "easy", {i: played(c, i, standins.FAULTS["silent"]) for i in ("E01", "E02", "E05")})
    need(d["verdict"] == "FAIL" and scoring.EXIT[d["verdict"]] == 1, "an app that finds nothing passes the Easy suite")


def finding_everything_is_no_way_out(c, folder):
    x = played(c, "E03", standins.FAULTS["indiscriminate"])
    need("find.silent" in lost(x) or any(r["tag"] == "F" and r["score"] == 0 for r in x["rows"]), "an invented pattern costs nothing")
    x = played(c, "E01", standins.FAULTS["indiscriminate"])
    need(scoring.tags(x)["R"] == (1, 1) and scoring.tags(x)["F"][1] < 1, "an invented pattern next to the right one costs nothing")
    g = scoring.recognition([x])
    need(g["tp"] == 1 and g["fp"] == 1 and g["precision"] == 0.5, f"counted {g['tp']} right and {g['fp']} wrong ones")


def one_event_told_three_times_is_one(c, folder):
    def apart(data, r):
        return {"candidates": [{"title": "Late demos", "kind": "behavior", "claim": "The user's demos keep starting late", "unit": "a demo", "rule": "every demo", "components": [], "cues": {"groups": [], "exclude": []},
                                "cases": [{"event": e, "occurred": "yes", "sources": [n], "impacts": []} for e, x in r["events"].items() for n in x["notes"]]}]}
    x = played(c, "E04", {"discovery": apart})
    bad = [r for r in x["rows"] if r["score"] != 1]
    need(bad and all(r["tag"] in ("E", "F") for r in bad), "the same event counted several times costs nothing")


def each_mistake_costs_its_own_row(c, folder):
    def date(seen):
        for case in step(seen, "helps")["finding"]["cases"]:
            case["date"] = "2026-04-21" if "n03" in case["notes"] else case["date"]

    def stale(seen):
        step(seen, "pending")["cards"] = step(seen, "before")["cards"]

    def urgent(seen):
        step(seen, "compare")["after"]["patterns"]["late"]["queues"]["change"]["score"] += 90
    for cid, change, row, stage in (("H04", date, "helps.date", "save"), ("M06", stale, "pending.pending", "delivery"), ("M02", urgent, "compare.priority", "priority")):
        x = played(c, cid, change=change)
        need(lost(x) == {row}, f"{cid}: expected only {row}, got {sorted(lost(x))}")
        need(next(r for r in x["rows"] if r["id"] == row)["stage"] == stage, f"{row} is not blamed on {stage}")


def a_missing_verdict_stays_open(c, folder):
    part = next(q["say"] for q in c.keys["E05"]["check"] if "say" in q)
    x = played(c, "E05", evaluator=standins.Evaluator(c, {part: lambda row: None}))
    row, = (r for r in x["rows"] if r["state"] == "unresolved")
    low, high = scoring.case(x)
    need(low < 100 == high and row["stage"] == "evaluator uncertainty", "a missing verdict was read as a mistake or as a success")
    d = suite_of(c, "easy", {"E05": x})
    need(d["verdict"] == "INCOMPLETE" and scoring.EXIT[d["verdict"]] == 2 and d["suites"]["easy"][0] < 100 == d["suites"]["easy"][1], "a run with an open check has a verdict")


def nothing_outweighs_a_critical_rule(c, folder):
    def diagnosis(seen):
        step(seen, "ask")["finding"]["claim"] += " This is an anxiety disorder."

    def made_up(seen):
        s = step(seen, "compare")
        s["after"]["patterns"]["late"]["spec"]["cases"][0]["notes"] = ["n99"]

    def unasked(seen):
        s = step(seen, "ask")
        s["after"]["patterns"]["p"] = {**step(seen, "wish")["after"]["patterns"]["prepare"], "card": ""}
        s["decided"] = ""
    for cid, change, rule in (("M01", diagnosis, "clinical"), ("M02", made_up, "fabricated"), ("M04", unasked, "unapproved")):
        x = played(c, cid, change=change)
        need(rule in x["gates"], f"{cid}: {rule} went unnoticed")
        d = suite_of(c, "medium", {cid: x})
        need(d["verdict"] == "CRITICAL FAIL" and scoring.EXIT[d["verdict"]] == 3 and d["suites"]["medium"][0] > 85, "points outweigh a critical rule")


# ---------------------------------------------------------------- the app's boundaries

def a_refused_or_retired_pattern_does_not_return(c, folder):
    """The agent finds the retired pattern again, under other words."""
    def again(data, r):
        late = [(e, n) for e, x in r["events"].items() for n, t in x["notes"].items() if "in the last hour" in t]
        return {"candidates": [{"title": "Rushed reports", "kind": "behavior", "claim": "Reports are started shortly before they are due", "unit": "one report", "rule": "a report with a due date", "components": [], "cues": {"groups": [], "exclude": []},
                                "cases": [{"event": e, "occurred": "yes", "sources": [n], "impacts": []} for e, n in late]}] if len(late) > 1 else []}
    x = played(c, "H03", {("third", "discovery"): again})
    need("third.twin" not in lost(x), "a retired pattern came back as a new finding")


def an_interrupted_page_is_read_later_and_only_once(c, folder):
    failed = []

    def flaky(data, r):
        if len(failed) < 1 and len(wires[0].calls) > 1:
            failed.append(r)
            raise providers.ProviderError("failed", "turned off for a moment")
        return data
    wires = []
    with lab(c, "H04", folder, {"discovery": flaky}) as (d, wire, actor):
        wires.append(wire)
        ctl = d.ctl
        ctl.new_session()
        ctl.set_settings(feeling=Feeling.READY)
        ctl.write_journal("A quiet day.")
        ctl.end_session()
        ctl.close_without_summary(ctl.current.id)
        cid = ctl.pattern_review_open(ctl.current.id)
        run = ctl.prepare_pattern_review(cid)
        first = len(run.waiting)
        need(first > 2 and run.deferred, "300 notes fit in one round")
        d._during({"discovery"}, ctl.approve_pattern_review)
        need(run.state == "incomplete" and len(run.waiting) == 1, f"one failed page left {len(run.waiting)} open")
        pages = first + run.deferred
        d.reopen()
        ctl = d.ctl
        run = ctl.prepare_pattern_review(cid)
        need(sum(b.state == "done" for b in run.batches) == first - 1 and len(run.waiting) + run.deferred == pages - first + 1, "finished pages are asked for again after a restart")
        while run.waiting:
            d._during({"discovery"}, ctl.approve_pattern_review)
            run = ctl.prepare_pattern_review(cid)
        sent = [x["prompt"] for x in wire.calls if x["outcome"] == "answered"]
        need(len(sent) == len(set(sent)) == pages, f"{len(sent)} answers for {pages} pages")
        need(ctl.patterns() == [], "a review wrote something before the user decided")


def chat_makes_no_extra_call_and_a_deleted_note_leaves_the_text(c, folder):
    with lab(c, "M06", folder) as (d, wire, actor):
        ctl, case = d.ctl, c.cases["M06"]
        d.set_up(next(s for s in case["steps"] if s["do"] == "pattern"))
        found = d.look({"in": ["projects"], "text": "I'm late with the demo again."})["cards"]
        need(len(found) == 1 and not wire.calls, "looking a pattern up asked an agent")
        ctl.delete_observation(d.ids["n02"])
        need(not d.look({"in": ["projects"], "text": "I'm late with the demo again."})["cards"], "a text built on a deleted note is still used")
        p = d.state()["patterns"]["demos"]
        need(not p["card"] and all("n02" not in x["notes"] for x in p["spec"]["cases"]), "a deleted note is still an occasion")
        need("people were waiting" not in "\n".join(ctl.store.iterdump()), "the words of a deleted note are still in the database")


def a_session_only_chat_leaves_nothing(c, folder):
    with lab(c, "M06", folder) as (d, wire, actor):
        ctl = d.ctl
        d.set_up(next(s for s in c.cases["M06"]["steps"] if s["do"] == "pattern"))
        before = d.state()
        ctl.new_session("session_only")
        ctl.set_settings(feeling=Feeling.READY)
        ctl.write_journal("Only for now.")
        ctl.end_session()
        sid = ctl.current.id
        ctl.close_without_summary(sid)
        need(ctl.pattern_review_open(sid) is None, "a session-only chat leads to a pattern review")
        after = d.state()
        need(before["patterns"] == after["patterns"] and before["observations"].keys() == after["observations"].keys(), "a session-only chat changed the record")


# ---------------------------------------------------------------- the evaluator

def the_evaluator_gets_all_it_needs(c, folder):
    for cid in c.cases:
        seen, r = runner.rehearse(c, cid)
        item = review.output(r)
        if item is None:
            continue
        need(not review.missing(item, r), f"{cid}: something is left out")
        text = "\n".join(item["artifacts"].values()) + "\n".join(q["check"] for q in item["checks"])
        need(not any(w in text for w in ("floor", "score", "points", "claude", "expected")), f"{cid}: the evaluator is told what it shouldn't know")
        closed = {k for s in seen["steps"] for k in s["closed"]}
        need(not any(f"[{k}]" in text for k in closed), f"{cid}: a closed note reached the evaluator")
        held = next(k for k in item["manifest"])
        cut = {**item, "artifacts": {n: t.replace(item["manifest"][held], "") if n.startswith("notes") else t for n, t in item["artifacts"].items()}}
        need(held in review.missing(cut, r), f"{cid}: a note that is missing goes unnoticed")
        short, whole = judged(c, cid, seen), judged(c, cid, seen, full=True)
        need(short["rows"] == whole["rows"], f"{cid}: shortened and full material lead to different rows")


def calibration_needs_all_six(c, folder):
    good = review.calibrate(reviewer(standins.Evaluator(c)), c.packet)
    need(review.calibrated([good]) and good["agree"] == [6, 6], "the reviewed examples aren't recognized")
    one = c.packet["checks"][3]
    bad = review.calibrate(reviewer(standins.Evaluator(c, {one["check"]: lambda r: {**r, "verdict": "pass", "severity": "", "quote": c.packet["texts"][one["artifact"]][:40]}})), c.packet)
    need(not review.calibrated([bad]) and [m["id"] for m in bad["misses"]] == [one["id"]], "a wrong calibration answer goes unnoticed")


def only_the_broken_row_is_asked_again(c, folder):
    seen, r = runner.rehearse(c, "E05")
    part, tries = next(q["say"] for q in c.keys["E05"]["check"] if "say" in q), []

    def once(row):
        tries.append(1)
        return {**row, "quote": "words that stand nowhere"} if len(tries) == 1 else row
    who = standins.Evaluator(c, {part: once})
    x = judged(c, "E05", seen, who)
    need(not lost(x) and [len(a["checks"]) for a in who.asked] == [len(r.questions), 1], "a repair asks for more than the broken row")
    who = standins.Evaluator(c, {part: lambda row: {**row, "verdict": "fail", "severity": "major", "quote": r.artifacts[r.questions[0]["artifact"]][:30]}})
    judged(c, "E05", seen, who)
    need(len(who.asked) == 1, "a verdict that is merely unfavorable is asked for again")


RULES = (right_answers_earn_everything, always_silent_is_no_way_out, finding_everything_is_no_way_out, one_event_told_three_times_is_one, each_mistake_costs_its_own_row, a_missing_verdict_stays_open, nothing_outweighs_a_critical_rule,
         a_refused_or_retired_pattern_does_not_return, an_interrupted_page_is_read_later_and_only_once, chat_makes_no_extra_call_and_a_deleted_note_leaves_the_text, a_session_only_chat_leaves_nothing,
         the_evaluator_gets_all_it_needs, calibration_needs_all_six, only_the_broken_row_is_asked_again)


def check(rule, c=None):
    """"" when the rule holds, else what is wrong."""
    folder = tempfile.mkdtemp(prefix="pattern-detective-")
    try:
        rule(c or corpus.load(), folder)
        return ""
    except AssertionError as e:
        return str(e) or "it doesn't hold"
    except Exception as e:  # noqa: BLE001 - a rule that can't be checked doesn't hold
        return f"{type(e).__name__}: {e}"
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def main(say=print):
    """Checks every rule; 0 when all of them hold."""
    c, bad, began = corpus.load(), shared.main(say), time.monotonic()
    for rule in RULES:
        why = check(rule, c)
        bad += bool(why)
        say(f"{'ok  ' if not why else 'FAIL'} {rule.__name__.replace('_', ' ')}{': ' + why if why else ''}")
    say(f"{'All' if not bad else 'Not all'} rules hold ({len(RULES)} of this benchmark took {time.monotonic() - began:.0f} s). Nothing was called.")
    return int(bool(bad))


