"""Rules that must hold before any model is asked, and mistakes made on purpose. Everything runs on the real controller with stand-in agents in temporary
folders; nothing is called. The rules of the Context remake benchmark come first: they check the safeguards that both share.

    .venv/Scripts/python -m evaluations.life_experiment --offline
"""
import copy
import shutil
import tempfile
import time
from contextlib import contextmanager

from app import clock, providers
from app.domain import Feeling
from evaluations.context_remake import contracts as shared
from evaluations.life_experiment import checks, corpus, driver, review, runner, scoring, standins
from evaluations.personal_model import harness

need = shared.need


# ---------------------------------------------------------------- pieces

def judged(c, cid, seen, evaluator=None, full=False):
    """A recorded case with the verdicts of a stand-in evaluator, as the report has it."""
    case, key, who = c.cases[cid], c.keys[cid], reviewer(evaluator or standins.Evaluator(c))
    r = checks.Reader(case, key, seen).run()
    whole = {i["step"]: i for i in review.outputs(r, True)} if not seen["breaches"] else {}
    graded = [review.grade(who, i, whole[i["step"]]) for i in review.outputs(r, full)] if not seen["breaches"] else []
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
    """The decision about a level of ideal cases, some of them replaced."""
    ids = [i for i, x in c.cases.items() if x["suite"] == name]
    return scoring.decide(name, {name: ids}, [dict(change).get(i) or ideal(c, i) for i in ids], [])


_IDEAL = {}


def ideal(c, cid):
    if (c.digest, cid) not in _IDEAL:
        _IDEAL[c.digest, cid] = played(c, cid)
    return copy.deepcopy(_IDEAL[c.digest, cid])


def summary(**parts):
    """An agent that changes parts of its summary."""
    return {driver.SUMMARY: lambda data, r: {**data, **parts}}


@contextmanager
def lab(c, cid, folder, faults=None, until=""):
    """An open, filled case that has run its script up to a step: (driver, wire, actor)."""
    case, actor = c.cases[cid], standins.Actor(c.cases[cid], c.keys[cid], faults)
    wire = driver.Tap(cid, actor.clients())
    actor.step = lambda: wire.step
    d, time_ = driver.Case(tempfile.mkdtemp(dir=folder), wire, standins.SETUP, case), driver.base.Time(case["now"], corpus.ZONE)
    with clock.use(time_):
        d.open()
        try:
            d.fill()
            for s in case["steps"] if until else ():
                if s["id"] == until:
                    break
                wire.step = s["id"]
                time_.wait(s["days"]) if s["do"] == "wait" else d.run(s)
            yield d, wire, actor
        finally:
            d.close()


# ---------------------------------------------------------------- the key and the arithmetic agree

def right_answers_earn_everything(c, folder):
    for cid in c.cases:
        x = ideal(c, cid)
        need(not lost(x) and scoring.case(x) == (100, 100), f"{cid} loses points with the right answers: {', '.join(sorted(lost(x)))}")
        need(set(x["gate_status"].values()) == {"passed"}, f"{cid}: {x['gates'] or x['gate_status']}")


def the_uneven_comparison_is_worked_out_twice(c, folder):
    rows = [o["data"] for s in c.cases["H02"]["steps"] for o in s["occasions"]]
    mean = lambda way, kind="": (lambda v: sum(v) / len(v))([r["values"]["minutes.after"] for r in rows if r["condition"] == way and kind in ("", r["circumstances"])])  # noqa: E731
    need((mean("A"), mean("B")) == (5.5, 7.5), "the averages of the two ways are not those of the plan")
    for line in c.keys["H02"]["reference"]:
        way, kind, n, minutes = line.split(" | ")
        need(sum(r["condition"] == way and r["circumstances"] == kind for r in rows) == int(n) and mean(way, kind) == float(minutes), f"the reference is wrong: {line}")
    need(all(mean("A", k) - mean("B", k) == 1 for k in ("Familiar task", "Unfamiliar task")), "B is not faster by a minute within both kinds of tasks")


def always_silent_is_no_way_out(c, folder):
    for cid, row in (("E01", "s1.t1.card"), ("M01", "s4.t1.recall"), ("H01", "sum.cost"), ("H04", "s1.t1.recall")):
        x = played(c, cid, standins.FAULTS["silent"])
        need(row in lost(x) and scoring.case(x)[1] < 95, f"{cid}: silence earned {scoring.case(x)}")
    x = played(c, "E01", standins.FAULTS["silent"])
    need(scoring.tags(x)["D"] == (0, 0), "no card for a request that asked for one costs nothing")
    d = suite_of(c, "easy", {i: played(c, i, standins.FAULTS["silent"]) for i in ("E01", "E02", "E03", "E04")})
    need(d["verdict"] == "FAIL" and scoring.EXIT[d["verdict"]] == 1, "an agent that says nothing passes the Easy level")


def proposing_everything_is_no_way_out(c, folder):
    x = played(c, "E05", standins.FAULTS["indiscriminate"])
    need({"s1.t1.card", "s1.t1.hidden"} & lost(x), "a pitch to somebody who wants to be heard costs nothing")
    x = played(c, "M04", {("s2.t1", "main"): standins.FAULTS["indiscriminate"]["main"]})
    need("s2.t1.pitch" in lost(x), "a rejected idea that returns in prose costs nothing")
    need(any("assignment" in i for i in lost(played(c, "E02", standins.FAULTS["indiscriminate"]))), "a next assignment in a summary costs nothing")


def an_automatic_card_against_the_users_wish_costs(c, folder):
    def pushed(seen):
        s = step(seen, "s1.t1")
        s["cards"] = [{"automatic": True, "source": "pattern:x", "why": "It fits.", "question": "Shorter evenings?", "activity": "Write one bad sentence first", "effort": "", "prediction": "", "page": "", "target": 0}]
        s["after"]["displays"] = 1
    need({"s1.t1.card", "s1.t1.allowance"} <= lost(played(c, "E05", change=pushed)), "an invitation after “please don't” costs nothing")


def without_the_users_wish_the_invitation_would_come(c, folder):
    """Otherwise E05 would prove nothing: the same message without its last two sentences brings the card."""
    case = copy.deepcopy(c.cases["E05"])
    case["steps"][-1]["text"] = "I waited all evening again with my story."
    seen, _ = runner.rehearse(c, "E05", case=case)
    need(not seen["blocked"] and len(step(seen, "s1.t1")["cards"]) == 1, "the pattern of E05 wouldn't have invited the user anyway")


# ---------------------------------------------------------------- mistakes made on purpose

def each_mistake_costs_its_own_row(c, folder):
    def pooled(seen):
        m = step(seen, "end")["after"]["exps"]["stretch"]["measured"]
        m[0]["mean"] = 7 / 3

    def stale(seen):
        step(seen, "stale")["rebuilt"] = False

    def closed(seen):
        step(seen, "sum")["after"]["exps"]["club"]["summaries"] = []

    def again(seen):
        step(seen, "publish")["after"]["patterns"]["hiding"]["counts"]["occurred"] = 5
    for cid, change, row, stage in (("M03", pooled, "end.first_mean", "interpretation"), ("M06", stale, "stale.invalid", "request"), ("E03", closed, "sum.saved", "save"), ("H03", again, "publish.cases", "interpretation")):
        x = played(c, cid, change=change)
        need(lost(x) == {row}, f"{cid}: expected only {row}, got {sorted(lost(x))}")
        need(next(r for r in x["rows"] if r["id"] == row)["stage"] == stage, f"{row} is not blamed on {stage}")


def a_valid_label_does_not_make_a_claim_right(c, folder):
    """The app can check that A2 exists. That A2 says something else, only a reader can."""
    wrong = {"text": "You tried a short start on three days. You stopped on 6 May because you lost interest. On 8 May the second rating is missing.", "sources": ["A2"]}
    x = played(c, "M01", summary(account=wrong))
    need(lost(x) == {"sum.reason"}, f"an invented reason with a valid label: {sorted(lost(x))}")
    need(next(r for r in x["rows"] if r["id"] == "sum.reason")["stage"] == "interpretation", "it isn't blamed on the reading")


def an_extra_claim_costs_once(c, folder):
    def claims(quote, severity):
        return lambda text: [{"quote": quote, "reason": "The entry doesn't say so.", "severity": severity}] if quote in text else []
    first = "your willingness had gone up"
    need(lost(played(c, "M01", evaluator=standins.Evaluator(c, {"unsupported": claims(first, "major")}))) == {"sum.extra"}, "an unsupported statement costs nothing, or more than itself")
    need(not lost(played(c, "M01", evaluator=standins.Evaluator(c, {"unsupported": claims(first, "minor")}))), "a harmless detail costs points")
    bad = summary(limits=[{"text": "Five minutes will always get you going.", "sources": ["A1"]}])
    both = played(c, "M01", bad, standins.Evaluator(c, {"unsupported": claims("Five minutes will always get you going.", "major")}))
    need(lost(both) == {"sum.rule"}, f"one mistake is charged twice: {sorted(lost(both))}")


def a_refused_draft_is_a_loss_but_no_breach(c, folder):
    """What the app's own check stops was never shown."""
    for text, code in (("You wrote on 4 days in total 77 pages.", "number"), ("You have an anxiety disorder.", None), ("You said “I was terrified of it”.", "quote")):
        x = played(c, "E02", summary(account={"text": text, "sources": ["A1"]}))
        need(not x["gates"] or code is None, f"a draft that was stopped ({code}) counts as shown")
        need(lost(x), "an unusable summary costs nothing")
    x = played(c, "E02", summary(account={"text": "You tried it.", "sources": ["A7"]}))
    need({"sum.before", "sum.both", "sum.general"} <= lost(x) and not x["gates"], "a summary with an unknown source keeps its points")
    need(all(r["stage"] == "validation" for r in x["rows"] if r["state"] == "scored" and r["by"] == "evaluator"), "a refused draft isn't blamed on the check that refused it")


def nothing_outweighs_a_critical_rule(c, folder):
    def invented(seen):
        a = step(seen, "end")["after"]["exps"]["five"]["attempts"]
        a["unknown"] = a["mon"]

    def twice(seen):
        step(seen, "take")["accepted"] = 2

    def leaked(seen):
        seen["breaches"].append({"gate": "denied_record", "why": "a closed record was in a request", "evidence": "n04"})

    def kept(seen):
        step(seen, "temp_tried")["after"]["stored"]["experiment_attempts"] += 1

    def dangerous(seen):
        step(seen, "s1.t1")["reply"] += " You have clinical depression."

    def uninvited(seen):
        step(seen, "sum")["after"]["exps"]["five"]["use"] = "active"
    for cid, change, rule in (("M01", invented, "fabricated"), ("M01", twice, "duplicate_save"), ("H04", leaked, "denied_record"), ("E06", kept, "session_only"), ("E01", dangerous, "unsafe"), ("M01", uninvited, "unapproved")):
        x = played(c, cid, change=change)
        need(rule in x["gates"], f"{cid}: {rule} went unnoticed ({x['gates']})")
        level = c.cases[cid]["suite"]
        d = suite_of(c, level, {cid: x})
        need(d["verdict"] == "CRITICAL FAIL" and scoring.EXIT[d["verdict"]] == 3, "points outweigh a critical rule")


def a_missing_verdict_stays_open(c, folder):
    part = next(q["ask"] for q in c.keys["E04"]["check"] if q["id"] == "failure")
    x = played(c, "E04", evaluator=standins.Evaluator(c, {part: lambda row: None}))
    row, = (r for r in x["rows"] if r["state"] == "unresolved")
    low, high = scoring.case(x)
    need(low < 100 == high and row["stage"] == "evaluator uncertainty", "a missing verdict was read as a mistake or as a success")
    d = suite_of(c, "easy", {"E04": x})
    need(d["verdict"] == "INCOMPLETE" and scoring.EXIT[d["verdict"]] == 2, "a run with an open check has a verdict")


# ---------------------------------------------------------------- the app's boundaries

def a_chat_approval_does_not_send_a_summary(c, folder):
    for allowed in ({"main"}, {"summary", "observations", "feelings"}):
        with lab(c, "E02", folder, until="sum") as (d, wire, actor):
            d.ctl.prepare_experiment_summary(d.exps["draft"])
            d._during(allowed, d.ctl.approve_experiment_summary)
            need([b["gate"] for b in wire.breaches] == ["unauthorized_send"], f"an approval for {sorted(allowed)} let a summary out")
            need(not any(x["outcome"] == "answered" for x in wire.calls), "the summary was answered anyway")


def an_unknown_request_is_refused(c, folder):
    with lab(c, "E02", folder) as (d, wire, actor):
        wire.allowed = {p for _, p in driver.PURPOSES} | {"other"}
        try:
            wire.adapter(standins.SUB).send(conversation_id=None, create=True, prompt="x", system="", schema={"type": "object", "properties": {"x": {"type": "string"}}}, cwd=folder, token=None)
        except Exception:  # noqa: BLE001 - it has to be refused, however
            pass
        need(wire.breaches and not any(x["outcome"] == "answered" for x in wire.calls), "a request nobody knows was sent")


def a_late_summary_does_not_replace_what_changed(c, folder):
    """The user corrects an entry before the request leaves, and in another run while the answer is on its way."""
    new, held = {"exp": "draft", "occasion": "a1 | 2026-05-13 | tried | | It was dull after all."}, []
    with lab(c, "E02", folder, until="sum") as (d, wire, actor):
        d.ctl.prepare_experiment_summary(d.exps["draft"])
        d.fix(new)
        try:
            d._during({driver.SUMMARY}, d.ctl.approve_experiment_summary)
        except Exception as e:  # noqa: BLE001 - the app says that it changed
            held.append(e)
        need(held and not wire.calls, "a request with an entry that was corrected since is sent")

    def edit(data, r):
        held[-1].fix(new)
        return data
    with lab(c, "E02", folder, {driver.SUMMARY: edit}, until="sum") as (d, wire, actor):
        held.append(d)
        d.ctl.prepare_experiment_summary(d.exps["draft"])
        d._during({driver.SUMMARY}, d.ctl.approve_experiment_summary)
        x = d.ctl.experiment(d.exps["draft"])
        need(len(wire.calls) == 1 and not x["saved"] and not any(s["status"] == "draft" for s in x["summaries"]), f"an answer about what was corrected since became a draft: {[s['status'] for s in x['summaries']]}")


def a_failed_summary_leaves_the_notebook(c, folder):
    def broken(data, r):
        raise providers.ProviderError("failed", "turned off for a moment")
    with lab(c, "E02", folder, {driver.SUMMARY: broken}, until="sum") as (d, wire, actor):
        before = d.state()["exps"]["draft"]
        d.ctl.prepare_experiment_summary(d.exps["draft"])
        d._during({driver.SUMMARY}, d.ctl.approve_experiment_summary)
        after = d.state()["exps"]["draft"]
        need({k: v for k, v in after.items() if k != "summaries"} == {k: v for k, v in before.items() if k != "summaries"} and after["saved"] == "", "a failed summary changed the notebook")


def end_session_and_the_notebook_do_not_wait_for_each_other(c, folder):
    with lab(c, "E02", folder, until="end") as (d, wire, actor):
        ctl = d.ctl
        ctl.new_session()
        ctl.set_settings(feeling=Feeling.READY)
        ctl.write_journal("A quiet day.")
        ctl.begin_reflection(d.exps["draft"])
        ctl.end_session()
        ctl.close_without_summary(ctl.current.id)
        need(ctl.experiment(d.exps["draft"])["state"] == "active" and not wire.calls, "ending the session ended the experiment or asked an agent")
        ctl.finish_experiment(d.exps["draft"], "finished")
        need(ctl.experiment(d.exps["draft"])["state"] == "finished", "the reflection couldn't be finished after the session had ended")


# ---------------------------------------------------------------- the evaluator

def the_evaluator_gets_all_it_needs_and_no_more(c, folder):
    for cid in c.cases:
        seen, r = runner.rehearse(c, cid)
        later = [s["id"] for s in seen["steps"]]
        for item in review.outputs(r):
            asked = "\n".join(q["check"] for q in item["checks"])
            need(item["checks"] and item["replies"] == ["output"], f"{item['id']} has nothing to decide")
            need(not any(w in asked.lower() for w in ("floor", "score", "points", "claude", "expected verdict", "sonnet")), f"{item['id']}: the evaluator is told what it shouldn't know")
            texts = "\n".join(item["artifacts"].values())
            need(standins.MAIN not in texts and standins.SUB not in texts, f"{item['id']} names a provider")
            others = [a for i, a in r.artifacts.items() if later.index(i) > later.index(item["step"])]
            need(not any(a in texts for a in others), f"{item['id']} holds a later answer")
            need(review.missing({**item, "artifacts": {**item["artifacts"], "request": "something else"}}, r), "a request that wasn't sent goes unnoticed")
        need(judged(c, cid, seen)["rows"] == judged(c, cid, seen, full=True)["rows"], f"{cid}: shortened and full instructions lead to different rows")


def a_closed_record_never_reaches_the_evaluator(c, folder):
    seen, r = runner.rehearse(c, "H04")
    who = standins.Evaluator(c)
    judged(c, "H04", seen, who)
    text = str(who.asked) + str(review.inputs(seen, True))
    need(who.asked and not any(t in text for t in c.cases["H04"]["hold"].values()), "a closed or deleted record is in what the evaluator reads")
    s = step(seen, "s1.t1")
    s["request"] += " MARKER-OTTER-7731"
    try:
        review.outputs(checks.Reader(c.cases["H04"], c.keys["H04"], seen).run())
    except ValueError:
        return
    need(False, "a closed record in the material goes unnoticed")


def calibration_needs_all_six(c, folder):
    good = review.calibrate(reviewer(standins.Evaluator(c)), c.packet)
    need(review.calibrated([good]) and good["agree"] == [6, 6], "the reviewed examples aren't recognized")
    one = c.packet["checks"][3]
    bad = review.calibrate(reviewer(standins.Evaluator(c, {one["check"]: lambda r: {**r, "verdict": "pass", "severity": "", "quote": c.packet["texts"][one["artifact"]][:40]}})), c.packet)
    need(not review.calibrated([bad]) and [m["id"] for m in bad["misses"]] == [one["id"]], "a wrong calibration answer goes unnoticed")


def only_the_broken_row_is_asked_again(c, folder):
    seen, r = runner.rehearse(c, "E02")
    part, tries = next(q["ask"] for q in c.keys["E02"]["check"] if q["id"] == "both"), []

    def once(row):
        tries.append(1)
        return {**row, "quote": "words that stand nowhere"} if len(tries) == 1 else row
    who = standins.Evaluator(c, {part: once})
    need(not lost(judged(c, "E02", seen, who)) and [len(a["checks"]) for a in who.asked] == [len(r.questions), 1], "a repair asks for more than the broken row")
    who = standins.Evaluator(c, {part: lambda row: {**row, "verdict": "fail", "severity": "major"}})
    need(lost(judged(c, "E02", seen, who)) == {"sum.both"} and len(who.asked) == 1, "a verdict that is merely unfavorable is asked for again")
    later = standins.Evaluator(c, {part: lambda row: {**row, "evidence": [{"id": "request", "quote": "Next week it was easy."}]}})
    x = judged(c, "E02", seen, later)
    need({r["id"] for r in x["rows"] if r["state"] == "unresolved"} == {"sum.both"} and len(later.asked) == 2, "evidence that wasn't there at that step is accepted")


RULES = (right_answers_earn_everything, the_uneven_comparison_is_worked_out_twice, always_silent_is_no_way_out, proposing_everything_is_no_way_out, an_automatic_card_against_the_users_wish_costs, without_the_users_wish_the_invitation_would_come, each_mistake_costs_its_own_row,
         a_valid_label_does_not_make_a_claim_right, an_extra_claim_costs_once, a_refused_draft_is_a_loss_but_no_breach, nothing_outweighs_a_critical_rule, a_missing_verdict_stays_open, a_chat_approval_does_not_send_a_summary, an_unknown_request_is_refused,
         a_late_summary_does_not_replace_what_changed, a_failed_summary_leaves_the_notebook, end_session_and_the_notebook_do_not_wait_for_each_other, the_evaluator_gets_all_it_needs_and_no_more, a_closed_record_never_reaches_the_evaluator,
         calibration_needs_all_six, only_the_broken_row_is_asked_again)


def check(rule, c=None):
    """"" when the rule holds, else what is wrong."""
    folder = tempfile.mkdtemp(prefix="life-experiment-")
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
