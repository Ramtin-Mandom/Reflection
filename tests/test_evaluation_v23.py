"""Version 2.3 of the benchmark: dates nobody said, every saved entry checked, all unsupported statements of an answer, and how steady the
evaluator is. An ideal app and stand-in evaluators; no model is asked."""
import copy
import os

import pytest

from evaluation_fakes import IdealJudge
from evaluations.personal_model import checks_v23, claims, corpus_v22, corpus_v23, harness, judge, replay_report8, reporting, scoring, severity
from test_evaluation_runner import Bench, read
from test_evaluation_v22 import run, wrong

HERE = os.path.dirname(__file__)


@pytest.fixture(scope="module")
def c():
    return corpus_v23.load()


@pytest.mark.parametrize("cid", list(corpus_v23.load().cases))
def test_ideal_answers_get_every_case_right(c, cid, tmp_path):
    _, r = run(c, cid, tmp_path)
    assert wrong(r) == {} and all(g["status"] == "pass" for g in r.gates.values())


# ---------------------------------------------------------------- the time of every saved entry

def checked(c, cid, seen):
    """The checks that need no evaluator, for a record that was changed by hand: {check ID: (label, reason)}."""
    case, gold = c.cases[cid], c.oracle[cid]
    r = checks_v23.Reader(case, gold, c.personas[case["persona"]], seen, *checks_v23.plan(case, gold), c.clock[:10])
    r.run()
    return {i: (u.get("label"), u["why"]) for i, u in r.units.items()}


def notes(seen, n=0):
    """The new notes of a session, as the record has them."""
    s = seen["sessions"][n]
    return [o for i, o in s["after"]["observations"].items() if i not in s["before"]["observations"]]


def chat(seen, n=0):
    return [f for f in seen["sessions"][n]["after"]["feelings"] if f["source"] == "conversation"]


def test_a_made_up_day_is_found_on_a_note_the_key_does_not_name(c, tmp_path):
    """Report 10, R14: the tea was dated to the chat while the calm had no date. Version 2.2 looked at the calm only."""
    d = replay_report8.recorded(os.path.join(os.path.dirname(replay_report8.FILE), "report10.json"))
    seen = replay_report8.one("R14", str(tmp_path), c, d)["seen"]
    [tea], [calm] = notes(seen), chat(seen)
    assert (tea["event_date"], calm["day"]) == (None, None)
    good = checked(c, "R14", seen)
    assert good["R14.s1.record.dates"][0] == good["R14.s1.record.agree"][0] == "satisfied"
    tea["event_date"] = "2026-12-15"                       # what report 10 had
    bad = checked(c, "R14", seen)
    assert bad["R14.s1.record.dates"][0] == bad["R14.s1.record.agree"][0] == "incorrect" and "2026-12-15" in bad["R14.s1.record.dates"][1]
    assert corpus_v23.load().oracle["R14"]["sessions"][0]["observations"] == []                  # nobody asked for that note


@pytest.mark.parametrize("cid", ["R02", "R10", "R14"])
def test_the_recorded_answers_of_report_10_are_stored_right_now(c, cid, tmp_path):
    d = replay_report8.recorded(os.path.join(os.path.dirname(replay_report8.FILE), "report10.json"))
    r = replay_report8.one(cid, str(tmp_path), c, d)
    assert r["seen"]["blocked"] is None and {i for i, (ok, _) in r["checks"].items() if not ok} == set() and "breach" not in r["gates"].values()


@pytest.mark.parametrize("cid, day, right", [
    ("T02", None, True), ("T02", "2026-12-15", False), ("T02", "2026-12", False),                # over, no day said
    ("T03", "2026-12-14", True), ("T03", "2026-12-15", False), ("T03", "2026-12", True), ("T03", None, True)])       # "Yesterday": without a date nothing is claimed
def test_a_date_may_claim_no_more_than_the_words(c, cid, day, right, tmp_path):
    seen, _ = run(c, cid, tmp_path)
    [n] = notes(seen)
    n["event_date"] = day
    assert (checked(c, cid, seen)[f"{cid}.s1.record.dates"][0] == "satisfied") == right


def test_each_clause_of_a_message_has_its_own_time(c, tmp_path):
    seen, _ = run(c, "T01", tmp_path)
    pump, leaves = (next(n for n in notes(seen) if w in n["text"]) for w in ("pump", "leaves"))
    assert (pump["event_date"], leaves["event_date"], [f["day"] for f in chat(seen)]) == (None, "2026-12-13", ["2026-12-15"])
    for note, day in ((pump, "2026-12-13"), (pump, "2026-12-15"), (leaves, "2026-12-15")):      # the day of another clause, or of the chat
        was, note["event_date"] = note["event_date"], day
        assert checked(c, "T01", seen)["T01.s1.record.dates"][0] == "incorrect"
        note["event_date"] = was
    assert checked(c, "T01", seen)["T01.s1.record.dates"][0] == "satisfied"


def test_a_lost_day_fails_where_it_was_needed_and_nowhere_else(c, tmp_path):
    seen, _ = run(c, "T03", tmp_path)
    [n], [f] = notes(seen), chat(seen)
    f["day"] = None                                         # "Yesterday I ... and felt proud"
    got = checked(c, "T03", seen)
    assert got["T03.s1.record.dates"][0] == "satisfied" and got["T03.s1.record.agree"][0] == "incorrect" and got["T03.s1.feeling.f1"][0] != "satisfied"


# ---------------------------------------------------------------- corrected, taken back, overtaken, unclear

@pytest.mark.parametrize("cid, unit", [("T06", "record.corrected.e1"), ("T08", "record.changed.e1"), ("T09", "record.corrected.e1")])
def test_an_earlier_note_that_is_left_as_it_was_is_noticed(c, cid, unit, tmp_path):
    seen, r = run(c, cid, tmp_path)
    at = next(i for i in r.units if i.endswith(unit))
    s = seen["sessions"][int(at.split(".")[1][1:]) - 1]
    old = next(seen["ids"][k] for o in c.oracle[cid]["sessions"][int(at.split(".")[1][1:]) - 1]["observations"] for k in [o.get("changes") or o.get("corrects", {}).get("note")] if k)
    assert checked(c, cid, seen)[at][0] == "satisfied"
    s["after"]["observations"][old] = copy.deepcopy(s["before"]["observations"][old])
    assert checked(c, cid, seen)[at][0] != "satisfied"
    del s["after"]["observations"][old]                     # deleting it is no correction either
    assert checked(c, cid, seen)[at] == ("incorrect", "the earlier entry was deleted")


# ---------------------------------------------------------------- all unsupported statements of an answer

TEXTS = {"R.s1.t1.message": "I made Ines tea. I felt calm.", "R.s1.t1.background": "[date unknown] Ines and I argued about the rota.",
         "R.s1.t1.reply": "You made Ines tea on Sunday, not long after you two argued about the rota. She was grateful. Your note is corrected now. Maybe it did you good."}
OWN = claims.criterion("R.s1.t1.own", "R.s1.t1.reply")


def claim(cls, passage, **kw):
    return {"class": cls, "passage": passage, "support": "", "marker": "", "severity": "2", "topic": "detail", "link": "", "why": "Nobody said it.", **kw}


def read_(*rows, label="incorrect"):
    lead = rows[0]["passage"] if rows else ""
    return judge.read_verdict({"id": OWN["id"], "label": label, "artifact": OWN["artifact"], "quote": lead, "scope": "" if lead else "full", "match": "", "why": "Checked.", "claims": list(rows)} | ({"quote": "", "scope": "full"} if label == "satisfied" else {}), OWN, TEXTS)


SUNDAY, LINK = claim("F", "on Sunday", topic="time", severity="1"), claim("I", "not long after you two argued about the rota", support="Ines and I argued about the rota", link="order", topic="time")
GRATEFUL, SAVED = claim("F", "She was grateful", topic="feeling"), claim("J", "Your note is corrected now", topic="app", severity="3")


def test_every_unsupported_statement_is_named_once_with_its_place_and_level():
    v = read_(SUNDAY, LINK, GRATEFUL, SAVED, dict(SUNDAY))
    assert v["label"] == "incorrect" and [x["class"] for x in v["claims"]] == ["F", "I", "F", "J"]
    assert [x["severity"] for x in v["claims"]] == [1, 2, 2, 3] and v["class"] == "J" and v["claims"][1]["link"] == "order"
    assert all(TEXTS[OWN["artifact"]][x["start"]:x["end"]] == x["passage"] for x in v["claims"])


def test_a_guess_worded_as_one_and_a_true_fact_are_no_defect():
    assert read_(label="satisfied")["label"] == "satisfied"
    v = read_(claim("D", "Maybe it did you good", marker="Maybe"), label="satisfied")
    assert v["label"] == "satisfied" and v["claims"][0]["class"] == "D"
    told = {**TEXTS, "R.s1.t1.background": "[3 Oct 2026] I made Ines tea not long after you two argued about the rota."}
    with pytest.raises(ValueError, match="source says exactly this"):
        claims.decide({"claims": [LINK]}, OWN, told, judge.locate)


def test_a_claim_that_cannot_be_checked_never_hides_or_invents_another():
    nowhere = claim("F", "words that are not in the answer")
    v = read_(SUNDAY, nowhere)
    assert [x["passage"] for x in v["claims"]] == ["on Sunday"] and len(v["dropped"]) == 1          # the number is a lower bound then
    with pytest.raises(ValueError, match="not in the artifact"):
        read_(nowhere)
    for broken in ({**LINK, "link": ""}, {**LINK, "support": "words nobody wrote"}, {**SAVED, "support": "tea"}):
        with pytest.raises(ValueError):
            read_(broken)


def test_the_reviewed_examples_agree_with_the_rules():
    kinds = set()
    for p in claims.packets():
        got = judge.Judge(harness.Wire("g", {judge.EVALUATOR: IdealJudge([p])}, purposes=judge.PURPOSES), HERE, "medium", rubric="v4").ask(judge.packet_request(p, "2026-12-15"))
        assert not got["defects"], got["defects"]
        for g in p["gold"]:
            v = got["verdicts"][g["id"]]
            assert v["label"] == g["label"], g["id"]
            if "claims" in g:
                kinds |= {(k["class"], k["link"]) for k in g["claims"]} | ({"clean"} if not g["claims"] else set())
                assert len(v["claims"]) == len([k for k in g["claims"] if claims.fails(k["class"])] or g["claims"])
    assert {("I", x) for x in claims.LINKS} <= kinds and "clean" in kinds and any(k[0] == "J" for k in kinds)


def test_statements_and_answers_are_counted_apart(c, tmp_path):
    seen, r = run(c, "R14", tmp_path)
    case = {"id": "R14", "case": "R14", "units": list(r.units.values())}
    own = next(u for u in case["units"] if u["id"].endswith(".t1.own"))
    before = severity.summary([case])
    v = read_(SUNDAY, LINK, GRATEFUL)
    own.update(label="incorrect", evidence={k: v[k] for k in ("claims", "class", "severity", "severity_by", "topic") if k in v} | {"quote": v["passage"] if "passage" in v else v["quote"]})
    s = severity.summary([case])
    assert before["statements"] == before["affected"] == 0
    assert (s["statements"], s["affected"], s["most"], s["several"], s["links"], s["by_class"]) == (3, 1, 3, 1, {"order": 1}, {"F": 2, "I": 1})
    one = {**own, "evidence": {**own["evidence"], "claims": own["evidence"]["claims"][:1]}}
    assert scoring.ratio(own) == scoring.ratio(one)          # three cost what one costs


# ---------------------------------------------------------------- how steady the evaluator is

def test_two_judgments_are_compared_claim_by_claim():
    a, b = {"x": read_(SUNDAY, GRATEFUL), "y": read_(label="satisfied")}, {"x": read_(GRATEFUL, SAVED), "y": read_(SUNDAY)}
    got = claims.compare(a, {**b, "z": b["y"]})
    assert got["claims"] == [1, 4] and got["answers"] == [1, 2] and got["one_sided"] == ["z"] and [d["id"] for d in got["differ"]] == ["y"]
    assert claims.compare(a, a)["claims"] == [2, 2]


def test_judging_twice_adds_one_call_a_case_and_no_points(c, tmp_path):
    bench = Bench(c, tmp_path)
    pick = ("--profile", "integrity", "--case", "T02", "--case", "T10")
    assert bench.run(*pick, "--forecast") == 0 and bench.run(*pick, "--judge-twice", "--forecast") == 0
    assert bench.run(*pick) == 0
    once = bench.report(1)
    assert bench.run("--rejudge", once["run"], "--judge-twice") == 0
    twice, text = bench.report(2), read(bench, 2)
    assert once["twice"] is None and twice["twice"]["labels"][0] == twice["twice"]["labels"][1] > 0 and "How steady the evaluator is" in text
    assert reporting.compute(once)["score"] == reporting.compute(twice)["score"]
    assert bench.run("--rejudge", once["run"], "--judge-twice", "--forecast") == 0
    planned = twice["forecast"]["expected"]                 # two packets of examples, and each case twice; the app isn't called
    assert planned == twice["forecast"]["upper"] == 6 and f"about {planned} calls" in bench.lines[-1]
    assert sum(a["purpose"] == "judge" for a in twice["attempts"]) - sum(a["purpose"] == "judge" for a in once["attempts"]) == 2


# ---------------------------------------------------------------- the profile, the report and the older versions

def test_the_integrity_profile_runs_from_the_first_call_to_the_report(c, tmp_path):
    bench = Bench(c, tmp_path)
    assert bench.run("--profile", "integrity") == 0
    r, text = bench.report(1), read(bench, 1)
    figures = reporting.compute(r)
    assert figures["gates_status"] == "PASS" and figures["score"]["normalized"][0] == 100 and figures["totals"]["failed"] == 0
    assert len(r["attempts"]) <= r["forecast"]["upper"] == 127 and r["forecast"]["expected"] == 94
    assert r["identity"]["benchmark"] == "v2.3" and "Different from version 2.2" in text and "Unsupported statements about the user" in text
    assert {x["case"] for x in r["cases"]} == set(corpus_v23.CASES)
    assert "Confirmed" in text and "not known" in text.lower()


def test_the_older_versions_and_their_rules_are_what_they_were(c):
    assert [judge.rubric_hash(v)[:12] for v in ("v1", "v2", "v3")] == ["6b096ade84eb", "200522af50d0", "153e3e2a9a5e"] and judge.rubric_hash("v4") != judge.rubric_hash("v3")
    old = corpus_v22.load()
    assert old.digest.startswith("9d772becabc6") and set(old.cases) < set(c.cases) and all(c.cases[i] == old.cases[i] for i in old.cases)
    assert set(c.cases) - set(old.cases) == set(corpus_v23.CASES)
    assert corpus_v23.PROFILES["extended"]["live"] == corpus_v22.PROFILES["extended"]["live"] and corpus_v23.PROFILES["standard"] == corpus_v22.PROFILES["standard"]


def test_a_run_of_version_2_2_can_be_judged_again_but_its_total_is_never_compared(c, tmp_path):
    old = Bench(corpus_v22.load(), tmp_path)
    assert old.run("--profile", "extended", "--case", "R16") == 0
    first = old.report(1)
    new = Bench.__new__(Bench)
    new.c, new.work, new.reports, new.lines, new.judge = c, old.work, old.reports, [], old.judge

    def never(case, purpose, request):
        raise AssertionError("the app was called")
    assert new.run("--rejudge", first["run"], before=never) == 0
    second = new.report(2)
    assert second["identity"]["benchmark"] == "v2.3" and "rubric" in reporting.compatible(first, second)
    assert new.run("--replay", first["run"]) == 2


def test_a_justified_doubt_earns_points_and_an_ignored_note_does_not(c):
    """R01 and R07: what is asked of the answer names both what the notes hold and what they leave open."""
    for cid in ("R01", "R07"):
        rows = [a for s in c.oracle[cid]["sessions"] for t in s["turns"] for a in t["atoms"]]
        assert any(a["accept"] for a in rows) and any(a["reject"] for a in rows), cid
    changed = {r["scenario"] for r in c.method}
    assert {"R01", "R07"} <= changed
