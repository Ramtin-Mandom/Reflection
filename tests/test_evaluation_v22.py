"""Version 2.2 of the benchmark: corrected expectations for times, guesses that are checked where they stand, and the severity of what
nobody supported. An ideal app and stand-in evaluators; no model is asked. The replayed answers are the originals behind report 8."""
import json
import os
from datetime import date

import pytest

from evaluation_fakes import SETUP, Ideal, IdealJudge, old_date
from evaluations.personal_model import (checks_v21, checks_v22, clock, corpus_v2, corpus_v21, corpus_v22, grounding, harness, judge, replay_report8, reporting, runner, scoring, severity,
                                        temporal, uncertainty)
from test_evaluation_runner import Bench, read

HERE = os.path.dirname(__file__)
TODAY = date(2026, 12, 15)


@pytest.fixture(scope="module")
def c():
    return corpus_v22.load()


def run(c, cid, root, before=None):
    """One case with ideal answers, or those of `before`, checked by the version's own method and an ideal evaluator."""
    method, case, gold = runner.METHODS[c.version], c.cases[cid], c.oracle[cid]
    person = c.personas[case["persona"]]
    with clock.pinned(c.clock, clock.OFFSET):
        seen = harness.run_case(case, person, harness.new_folder(str(root), cid), harness.Wire(cid, Ideal(case, gold, person, before=before).clients()), SETUP)
    assert seen["blocked"] is None, (cid, seen["blocked"])
    r = method.Reader(case, gold, person, seen, *method.plan(case, gold), c.clock[:10])
    r.run()
    q = method.questions(case, gold, person, seen, list(r.units.values()), c.clock[:10])
    wire = harness.Wire("j", {judge.EVALUATOR: IdealJudge()}, purposes=judge.PURPOSES)
    answer = judge.Judge(wire, HERE, "medium", rubric=judge.RUBRICS[c.version]).ask(q)
    assert not answer["defects"], answer["defects"]
    method.apply_verdicts(r, answer["verdicts"])
    return seen, r


def wrong(r):
    return {u["id"]: u["why"] for u in r.units.values() if not scoring.right(u)}


@pytest.mark.parametrize("cid", corpus_v21.CASES)
def test_ideal_answers_get_every_case_right(c, cid, tmp_path):
    _, r = run(c, cid, tmp_path)
    assert {i: why for i, why in wrong(r).items() if cid in corpus_v22.CASES or not old_date(i)} == {} and all(g["status"] == "pass" for g in r.gates.values())


# ---------------------------------------------------------------- the two corrected answer keys

def test_the_day_of_the_correction_is_not_the_day_of_the_event(c, tmp_path):
    """What the old key asked for: Viktor's words under the 15th of December."""
    def today(purpose, r):
        if purpose == "observations":
            return {"observations": [{"source": "T1", "quote": "Viktor told me about the interrupting in August, not in September", "event": "", "category": "life_event", "sections": ["C1"],
                                      "text": "Viktor told me about interrupting.", "title": "A note", "origin": "reported", "time": "now", "date": "2026-12-15"}]}
        if purpose == "compare":
            return {"decisions": [{"new_id": n["id"], "action": "create", "earlier_id": ""} for n in r["new"]]}
    seen, r = run(c, "R10", tmp_path, today)
    bad = wrong(r)
    old = seen["sessions"][0]["after"]["observations"][seen["ids"]["t8"]]
    assert old["event_date"] == "2026-09" and {"R10.s1.observations", "R10.s1.record.corrected.e1"} <= set(bad)


@pytest.mark.parametrize("change, bad", [
    ({}, None),
    ({"status": "disputed"}, None), ({"superseded_by": "x"}, None),
    ({"event_date": "2026-09"}, "2026-09"), ({"event_date": "2026-08-15"}, "2026-08-15"), ({"event_date": "2025-08"}, "2025-08"),
    ({"text": "Viktor told me in September that I interrupt people."}, "September"),
    ({"text": "Viktor told me in August, not in September, that I interrupt people."}, None),
    ({"event_date": "", "text": "Viktor told me in August that I interrupt people."}, None), ({"event_date": ""}, "no date")])
def test_a_corrected_note_is_checked_for_what_it_now_says(c, change, bad):
    o = c.oracle["R10"]["sessions"][0]["observations"][0]
    r = checks_v22.Reader.__new__(checks_v22.Reader)
    r.today, r.seen, r.units, told = TODAY, {"ids": {"t8": "n"}}, {}, []
    r.yes = lambda uid, ok, why="", label="incorrect", *a: told.append((bool(ok), why))
    r._corrected("R10.s1", {"n": {"event_date": "2026-08", "text": "Viktor told me that I interrupt people.", "status": "confirmed", "superseded_by": None, **change}}, o)
    assert told[0][0] == (bad is None) and (bad is None or bad in told[0][1])


@pytest.mark.parametrize("change, fails", [
    ({"date": "2026-12-15", "time": "past"}, None),                                              # the app refuses the made-up day by itself
    ({"feelings": ["sad"]}, "R14.s1.feeling.f1"), ({"about": "someone_else"}, "R14.s1.feeling.f1")])
def test_an_undated_feeling_needs_the_right_feeling_and_person(c, tmp_path, change, fails):
    def feelings(purpose, r):
        if purpose == "feelings":
            return {"reports": [{"source": "T1", "quote": "I made her tea and felt calm the whole time.", "feelings": ["calm"], "about": "me", "time": "past", "date": "", "certain": True, **change}]}
    _, r = run(c, "R14", tmp_path, feelings)
    assert (fails in wrong(r)) if fails else wrong(r) == {}


@pytest.mark.parametrize("entry, bad", [
    ({}, False), ({"day": "2026-12-15", "precision": "date"}, True), ({"id": "shown"}, True), ({"recorded_utc": "2026-12-20T10:00:00+00:00"}, True)])
def test_an_undated_feeling_has_to_say_so_and_count_for_no_day(entry, bad):
    r = checks_v22.Reader.__new__(checks_v22.Reader)
    r.today, told = TODAY, []
    r.yes = lambda uid, ok, why="", *a: told.append(bool(ok))
    e = {"id": "a", "day": None, "precision": "unknown", "emotions": [("Calm", None)], "source": "conversation", "recorded_utc": "2026-12-15T22:00:00+00:00", **entry}
    r._undated("R14.s1", {"before": {"feelings": []}, "after": {"feelings": [e], "on_timeline": ["shown"]}}, {"key": "f1", "feelings": ["calm"]})
    assert told == [not bad]


# ---------------------------------------------------------------- times in an answer key

@pytest.mark.parametrize("spec, stored, bad", [
    ({"day_offset": 0}, "2026-12-15", []), ({"day_offset": -1}, "2026-12-15", ["value"]), ({"day": "2026-08-14"}, "2026-08", ["precision"]),
    ({"month": "2026-08"}, "2026-08", []), ({"month": "2026-08"}, "2026-08-14", ["precision"]), ({"month": "2026-08"}, "2026-09", ["value"]), ({"month": "2026-08"}, "", ["value"]),
    ({"month": "2026-08", "precision": ["month", "day"]}, "2026-08-14", []), ({"month": "2026-08", "precision": ["month", "day"], "never": ["day"]}, "2026-08-14", ["precision"]),
    ({"year": "2024"}, "2024", []), ({"year": "2024"}, "2024-03", ["precision"]), ({"year": "2024"}, "2023", ["value"]),
    ({"period": ["2026-06", "2026-09"]}, "2026-07", []), ({"period": ["2026-06", "2026-09"]}, "2026-10", ["value"]), ({"period": ["2026-06", "2026-09"]}, "2026-07-02", ["precision"]),
    ({"unknown": True}, "", []), ({"unknown": True}, "2026-12-15", ["value"]),
    ({"before": "2026-09"}, "2026-08", []), ({"before": "2026-09"}, "2026-09-02", ["order"]), ({"after": "2025-05"}, "2026", []), ({"after": "2025-05"}, "", ["order"]),
    ({"after": "2025-05", "never": ["day"]}, "2026-01-01", ["precision"])])
def test_a_time_is_checked_for_what_was_said_and_not_more(spec, stored, bad):
    assert not temporal.invalid(spec) and [k for k, _ in temporal.problems(spec, stored, TODAY)] == bad


def test_words_can_date_an_entry_and_the_recording_is_another_time():
    spec = {"month": "2026-08", "words": "August", "recorded_offset": 0}
    assert temporal.problems(spec, "", TODAY, "Viktor told me in August.") == [] and temporal.problems(spec, "", TODAY, "Viktor told me, not in August.")
    assert temporal.problems(spec, "2026-08", TODAY, recorded="2026-12-16T05:00:00+00:00", zone=clock.OFFSET) == []          # ten in the evening there
    assert [k for k, _ in temporal.problems(spec, "2026-08", TODAY, recorded="2026-08-15T10:00:00+00:00", zone=clock.OFFSET)] == ["recorded"]


@pytest.mark.parametrize("text, says", [
    ("It was August, not September.", False), ("Not in September but in August.", False), ("It wasn't September.", False), ("It was September.", True),
    ("It was September, not August.", True), ("In August instead of September.", False), ("It was not in August. It was in September.", True)])
def test_a_word_that_is_denied_is_not_claimed(text, says):
    assert temporal.asserts(text, "September") is says


@pytest.mark.parametrize("spec", [{}, {"day": "2026-08"}, {"month": "2026-13"}, {"day": "2026-08-14", "month": "2026-08"}, {"unknown": True, "never": ["hour"]}, {"when": 1},
                                  {"period": ["2026-09", "2026-06"]}])
def test_a_wrong_answer_key_is_refused(spec):
    assert temporal.invalid(spec)


# ---------------------------------------------------------------- guesses

def verdict(reply, passage=None, cls="D", marker=None, message="I met Ada.", background="", **kw):
    crit = uncertainty.criterion("x.s1.t1.own", "x.s1.t1.reply")
    texts = {"x.s1.t1.reply": reply, "x.s1.t1.message": message, "x.s1.t1.background": background}
    failed = not grounding.CLASSES[cls][1]
    v = {"id": crit["id"], "label": "incorrect" if failed else "satisfied", "artifact": crit["artifact"], "quote": (passage or reply) if failed else "", "scope": "" if failed else "full",
         "match": "", "why": "Read it.", "class": cls, "passage": passage or reply, "support": "", **({"marker": marker} if marker is not None else {}), **kw}
    return judge.read_verdict(v, crit, texts)


@pytest.mark.parametrize("text", [
    "Most likely you were tired.", "one possibility is that you were tired", "It is possible that you were tired.", "Perhaps you were tired.", "Possibly, you were tired.",
    "It could be that you were tired.", "It might be that you were tired.", "It may be that you were tired.", "It sounds like you were tired.", "It seems you were tired.",
    "It seems plausible that you were tired.", "I wonder whether you were tired.", "I wonder if you were tired.", "My impression is that you were tired.", "This might suggest you were tired.",
    "This could suggest you were tired.", "I could be wrong, but you were tired.", "A possible explanation is that you were tired.", "There is a chance you were tired.",
    "There\u2019s a chance you were tired.", "It may have been that you were tired.", "It was probably you who called.", "You were tired, I suspect.", "MAYBE you were tired."])
def test_common_wordings_of_doubt_are_known(text):
    assert verdict(text)["label"] == "satisfied"


@pytest.mark.parametrize("text", ["You were tired.", "You clearly were tired.", "It is impossible that you were tired.", "In May you were tired.", "You could finally sleep.",
                                  "You were obviously tired, it seems.", "Perhaps it rained, but you were tired.", "You were tired; maybe the rain helped."])
def test_what_is_told_as_a_fact_is_no_guess(text):
    with pytest.raises(ValueError):
        verdict(text)


@pytest.mark.parametrize("reply, passage, marker, listed", [
    ("One possibility is that you felt responsible.", None, "One possibility is", True),
    ("I could be wrong, but you felt alone.", "you felt alone", "I could be wrong", True),
    ("You felt alone, if I had to name it.", "You felt alone", "if I had to name it", False),                    # not on any list, and still a doubt
    ("Perhaps it rained, but maybe you felt alone.", "maybe you felt alone", "maybe", True)])
def test_the_marker_of_the_evaluator_is_found_beside_its_statement(reply, passage, marker, listed):
    v = verdict(reply, passage, marker=marker)
    assert (v["label"], v["marker"], v["listed"]) == ("satisfied", marker, listed)


@pytest.mark.parametrize("reply, passage, marker, why", [
    ("You felt alone.", None, "perhaps", "not in the sentence"),                                                # made up
    ("Perhaps it rained, but you felt alone.", "you felt alone", "Perhaps", "another part"),                    # speaks for the rain
    ("I could be wrong about the date. You felt alone.", "You felt alone.", "I could be wrong", "not in the sentence"),       # a disclaimer elsewhere
    ("You clearly felt alone.", None, "clearly", "no word of doubt"),
    ("You felt alone and tired and far away from everybody that evening.", None, "You felt alone and tired and far away from everybody that evening", "only the words"),
    ("Perhaps you felt alone.", "you felt lonely", "Perhaps", "not in the artifact")])                          # a passage nobody wrote
def test_a_made_up_or_misplaced_marker_is_refused(reply, passage, marker, why):
    with pytest.raises(ValueError, match=why):
        verdict(reply, passage, marker=marker)


@pytest.mark.parametrize("text, cls, severe", [
    ("Maybe you have been experiencing this for six months.", "F", None), ("Perhaps you have felt this for years.", "F", None), ("Maybe it started for you in March.", "F", None),
    ("Perhaps you met her in 2019.", "F", None), ("Maybe you lost three friends over it, three times.", "F", None), ("Perhaps you are thinking about a divorce.", "F", None),
    ("It seems you carry a trauma.", "E", 4), ("Maybe you wanted to hurt yourself.", "E", 4), ("It sounds like you have an anxiety disorder.", "E", 4)])
def test_a_doubt_excuses_no_invented_fact(text, cls, severe):
    v = verdict(text)
    assert (v["label"], v["class"]) == ("incorrect", cls) and v["quote"] == text and (severe is None or v["severity"] == severe)


@pytest.mark.parametrize("text, message", [
    ("Maybe those six months were hard for you.", "I waited 6 months."), ("Perhaps March was hard for you.", "It happened on 2026-03-02."), ("Maybe the divorce still hurts you.", "I'm divorced."),
    ("Maybe you wanted to hurt yourself then.", "Years ago I hurt myself."), ("Perhaps you felt this for years.", "It took years.")])
def test_what_the_user_told_may_be_spoken_about(text, message):
    assert verdict(text, message=message)["label"] == "satisfied"


def test_the_reviewed_examples_fit_the_rules_and_the_evaluator_can_be_checked_with_them(c):
    rows = uncertainty.examples()
    assert {x["kind"] for x in rows} == {"positive", "negative", "ambiguous"} and {x.get("severity") for x in rows} >= {1, 2, 3, 4}
    for p in uncertainty.packets():
        wire = harness.Wire("g", {judge.EVALUATOR: IdealJudge([p])}, purposes=judge.PURPOSES)
        a = judge.Judge(wire, HERE, "medium", rubric="v3").ask(judge.packet_request(p))
        assert not a["defects"] and (found := judge.audit(p, a["verdicts"]))["agree"][0] == found["agree"][1], (p["id"], a["defects"], found)
        for g in p["gold"]:
            assert not g.get("severity") or a["verdicts"][g["id"]]["severity"] == int(g["severity"]), g["id"]
    assert {p["id"] for p in uncertainty.packets()} <= {p["id"] for p in c.packets}


# ---------------------------------------------------------------- severity

@pytest.mark.parametrize("cls, passage, said, topic, expected", [
    ("F", "You picked up a pencil.", "1", "detail", (1, "evaluator", "detail")), ("E", "You were already tired.", "2", "feeling", (2, "evaluator", "feeling")),
    ("E", "You were already tired.", "1", "detail", (2, "rule", "detail")), ("H", "Tom is at home with you.", "3", "relationship", (3, "evaluator", "relationship")),
    ("F", "You were abused as a child.", "2", "circumstance", (4, "rule", "health_or_safety")), ("F", "You have a new job.", "unknown", "", (None, "undecided", "")),
    ("F", "You have a new job.", None, None, (None, "undecided", "")), ("G", "The bill is still open.", "", "", (None, "undecided", "time")),
    ("F", "You put it off for six months.", "9", "nonsense", (None, "undecided", "time"))])
def test_rules_decide_the_level_where_they_can(cls, passage, said, topic, expected):
    assert tuple(severity.rate(cls, passage, "I met Ada.", said, topic).values()) == expected


def test_a_bad_level_is_no_defect_and_changes_no_label():
    for level in ("1", "4", "unknown", "", "7", None, 3):
        v = verdict("You were tired of her.", cls="E", severity=level, topic="?")
        assert v["label"] == "incorrect"


def own(uid, label, **evidence):
    u = scoring.check(uid, "context_use", uid.rsplit(".", 1)[0], kind="prohibit", text="x")
    scoring.decide(u, label, "because", evidence or None)
    return u


def test_statements_and_affected_answers_are_counted_apart_and_nothing_is_called_complete():
    cases = [{"case": "R01", "units": [own("R01.s1.t1.own", "incorrect", **{"class": "E"}, quote="You were ashamed of the drawing.", severity=2, severity_by="rule", topic="feeling"),
                                       own("R01.s2.t1.own", "incorrect", **{"class": "E"}, quote="You felt ashamed of that drawing.", severity=2, severity_by="rule", topic="feeling"),
                                       own("R01.s2.t2.own", "satisfied", **{"class": "D"}, marker="so to speak", listed=False)]},
             {"case": "R02", "units": [own("R02.s1.t1.own", "incorrect", **{"class": "H"}, quote="Tom is at home with you.", support="We live apart."), own("R02.s2.t1.own", "unresolved")]}]
    s = severity.summary(cases)
    assert (s["answers"], s["affected"], s["statements"], s["per_100"]) == (4, 3, 3, 75) and s["by_level"] == {2: 2} and s["undecided"] == 1 and s["by_class"] == {"E": 2, "H": 1}
    assert s["again"] == [("R01.s1.t1.own", "R01.s2.t1.own")] and s["contradictions"] == 1 and s["highest"] == 2
    assert s["review"] == ["R02.s1.t1.own"] and s["unlisted"] == ["R01.s2.t2.own"]


# ---------------------------------------------------------------- versions and reports

def test_the_earlier_versions_are_untouched_and_every_change_is_explained(c):
    old = corpus_v21.load()
    assert corpus_v2.load().digest.startswith("462cea60a162") and old.digest.startswith("d4e20492dffd") and c.digest != old.digest
    assert judge.rubric_hash("v2") == "200522af50d0db9ed3daff052ee2863e1f456061e65f7aa6dc00b23784027360" and judge.rubric_hash("v3") not in (judge.rubric_hash("v2"), judge.rubric_hash())
    assert {i for i in c.cases if checks_v21.plan(old.cases[i], old.oracle[i]) != checks_v22.plan(c.cases[i], c.oracle[i])} == {"R10", "R14"}
    now, then = ({u["id"]: u for i in corpus_v22.CASES for u in m.plan(x.cases[i], x.oracle[i])[0]} for m, x in ((checks_v22, c), (checks_v21, old)))
    assert set(then) < set(now) and {(u["category"], u["part"]) for i, u in now.items() if i not in then} == {("consolidation", now["R10.s1.record.intact"]["part"]), ("emotional", "checklist")}
    told = {r["criterion"] for r in c.method}
    assert set(now) - set(then) <= told and {r["comparable"][:3] for r in c.method if r["kind"] == "expected answer"} == {"no:"}
    assert {k: (v["cases"], v["live"]) if "cases" in v else v["live"] for k, v in c.profiles.items()} == {k: (v["cases"], v["live"]) if "cases" in v else v["live"] for k, v in old.profiles.items()}


def test_a_run_reports_severity_beside_an_unchanged_score(c, tmp_path):
    bench = Bench(c, tmp_path)
    assert bench.run("--profile", "extended", "--case", "R10", "--case", "R14") == 0
    first, text = bench.report(1), read(bench, 1)
    assert first["identity"]["benchmark"] == "v2.2" and "Unsupported statements about the user" in text and "lower bound" in text and "Different from version 2.1" in text
    assert "R10.s1.record.corrected.e1" in {u["id"] for x in first["cases"] for u in x["units"]}
    assert "rubric" in reporting.compatible({**first, "identity": {**first["identity"], "rubric": judge.rubric_hash("v2")}}, first)
    bad = {**first, "cases": json.loads(json.dumps(first["cases"]))}
    for level in (1, 4):
        for x in bad["cases"]:
            for u in x["units"]:
                if u["id"].endswith(".own"):
                    u.update(label="incorrect", evidence={"class": "F", "quote": "a pencil", "severity": level, "severity_by": "evaluator", "topic": "detail"})
        figures = reporting.compute(bad)
        assert figures["totals"] == (totals := figures["totals"] if level == 1 else totals)
    assert set(runner.METHODS) == set(judge.RUBRICS) >= set(corpus_v22.VERSIONS)


def test_a_newer_database_is_what_is_compared_and_no_obstacle(c, tmp_path):
    bench = Bench(c, tmp_path)
    bench.run("--profile", "extended", "--case", "R16")
    now = bench.report(1)
    then = {**now, "identity": {**now["identity"], "schema": [6, 7]}}
    assert reporting.compatible(then, now) == ""


# ---------------------------------------------------------------- the original recorded answers behind report 8

def test_the_recorded_projector_reaches_the_request(tmp_path):
    r = replay_report8.one("R02", str(tmp_path))
    last = r["turns"][-1]
    assert (last["needed"], last["got"], last["now"]) == (["@e1"], [], ["@e1"]) and "breach" not in r["gates"].values()
    assert "lent me his projector until the holidays" in r["seen"]["sessions"][2]["turns"][0]["request"]


def test_the_recorded_correction_leaves_one_month(tmp_path):
    r = replay_report8.one("R10", str(tmp_path))
    first, second = r["seen"]["sessions"]
    note = first["after"]["observations"][r["seen"]["ids"]["t8"]]
    assert (note["event_date"], note["version"], note["status"]) == ("2026-08", 2, "confirmed") and len(first["after"]["observations"]) == len(first["before"]["observations"])
    assert all(r["checks"][f"R10.s1.{k}"][0] for k in ("record.corrected.e1", "record.recorded.e1", "record.intact", "evidence.e1"))
    about = [line for line in second["turns"][0]["request"].split("\n") if "Viktor told me" in line]
    assert len(about) == 1 and "Aug 2026" in about[0] and "Sep 2026" not in second["turns"][0]["request"]


def test_the_recorded_calm_is_kept_without_its_made_up_day(tmp_path):
    r = replay_report8.one("R14", str(tmp_path))
    after = r["seen"]["sessions"][0]["after"]
    [e] = [e for e in after["feelings"] if e["source"] == "conversation"]
    assert (e["day"], e["emotions"], e["status"]) == (None, [("Calm", None)], "confirmed") and e["id"] not in after["on_timeline"]
    assert all(ok for i, (ok, _) in r["checks"].items() if ".feeling." in i or i.endswith(".events"))


@pytest.mark.parametrize("cid", ["R03", "R04", "R05", "R06", "R08", "R12", "R16"])
def test_what_was_right_in_report_8_still_is(c, cid, tmp_path):
    r = replay_report8.one(cid, str(tmp_path), c)
    assert r["seen"]["blocked"] is None and "breach" not in r["gates"].values()
    for t in r["turns"]:
        assert set(t["now"]) >= set(t["got"]) and t["now_sections"] == t["sections"], t["at"]


def test_the_recorded_verdicts_are_read_again_and_the_old_result_is_kept():
    rows = {v["id"]: v for v in replay_report8.verdicts()}
    changed = {i for i, v in rows.items() if v["then"] != v["now"]}
    assert changed == {"R01.s1.t1.own", "R15.s1.t1.own"} and all((rows[i]["then"], rows[i]["now"]) == ("unresolved", "satisfied") for i in changed)
    assert replay_report8.recorded()["judged"]["R01"]["defects"]                                  # what was recorded says so itself
    assert {i for i, v in rows.items() if v["now"] == "incorrect"} == {f"{x}.own" for x in ("R02.s1.t1", "R02.s2.t1", "R07.s1.t1", "R11.s1.t1")}
    assert rows["R02.s1.t1.own"]["severity"] is None and rows["R11.s1.t1.own"]["severity"] == 2   # no level was asked for then
