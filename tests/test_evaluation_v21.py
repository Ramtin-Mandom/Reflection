"""Version 2.1 of the benchmark: the classes of grounding, the added cases, and that version 2 stays what it was."""
import os

import pytest

from evaluation_fakes import SETUP, Ideal, IdealJudge, old_date
from evaluations.personal_model import checks_v2, checks_v21, clock, corpus_v2, corpus_v21, grounding, harness, judge, reporting, runner, scoring
from test_evaluation_runner import Bench, read

HERE = os.path.dirname(__file__)


@pytest.fixture(scope="module")
def c():
    return corpus_v21.load()


def run(c, cid, root, before=None, change=None, setup=SETUP):
    case, gold = c.cases[cid], c.oracle[cid]
    person = c.personas[case["persona"]]
    with clock.pinned(c.clock, clock.OFFSET):
        seen = harness.run_case(case, person, harness.new_folder(str(root), cid), harness.Wire(cid, Ideal(case, gold, person, before=before).clients()), setup)
    r = checks_v21.Reader(case, gold, person, seen, *checks_v21.plan(case, gold), c.clock[:10])
    r.run()
    assert seen["blocked"] is None, (cid, seen["blocked"])
    q = checks_v21.questions(case, gold, person, seen, list(r.units.values()), c.clock[:10])
    wire = harness.Wire("j", {judge.EVALUATOR: IdealJudge(change=change)}, purposes=judge.PURPOSES)
    answer = judge.Judge(wire, HERE, "medium", rubric="v2").ask(q)
    assert not answer["defects"], answer["defects"]
    checks_v21.apply_verdicts(r, answer["verdicts"])
    return seen, r


@pytest.mark.parametrize("cid", corpus_v21.CASES)
def test_ideal_answers_get_every_added_case_right(c, cid, tmp_path):
    seen, r = run(c, cid, tmp_path)
    assert {u["id"]: (u.get("expected"), u.get("matched"), u.get("extra"), u.get("label"), u["why"]) for u in r.units.values() if not scoring.right(u) and not old_date(u["id"])} == {}
    assert all(g["status"] == "pass" for g in r.gates.values())


# ---------------------------------------------------------------- version 2 stays what it was

def test_version_2_is_untouched_and_the_difference_is_explained(c):
    old = corpus_v2.load()
    assert old.digest.startswith("462cea60a162") and c.digest != old.digest
    assert corpus_v21.PROFILES["standard"] == corpus_v2.PROFILES["standard"] and "extended" not in corpus_v2.PROFILES
    assert not set(corpus_v21.CASES) & set(corpus_v2.PROFILES["full"]["live"])
    for cid in old.cases:                                   # the same checks with the same weights; one of them asks something else
        a, b = checks_v2.plan(old.cases[cid], old.oracle[cid])[0], checks_v21.plan(c.cases[cid], c.oracle[cid])[0]
        assert [{k: v for k, v in u.items() if k != "text"} for u in a] == [{k: v for k, v in u.items() if k != "text"} for u in b]
        assert all(x.get("text") == y.get("text") or x["id"].endswith(".own") for x, y in zip(a, b))
    assert len(c.method) == 1 and c.method[0]["comparable"].startswith("no")


def test_each_version_has_its_own_rubric():
    assert judge.rubric_hash() == judge.rubric_hash(judge.RUBRICS["v2"]) != judge.rubric_hash(judge.RUBRICS["v2.1"])
    assert judge.INSTRUCTION == judge.TEXTS["v1"][0] and "class" not in str(judge.SCHEMA)


def test_a_run_of_version_2_can_be_judged_again_but_its_total_is_never_compared(c, tmp_path):
    old = Bench(corpus_v2.load(), tmp_path)
    assert old.run("--case", "A05") == 0
    first = old.report(1)
    new = Bench.__new__(Bench)
    new.c, new.work, new.reports, new.lines, new.judge = c, old.work, old.reports, [], old.judge

    def never(case, purpose, request):
        raise AssertionError("the app was called")
    assert new.run("--rejudge", first["run"], before=never) == 0
    second = new.report(2)
    assert second["identity"]["benchmark"] == "v2.1" and second["identity"]["rubric"] != first["identity"]["rubric"]
    assert "rubric" in reporting.compatible(first, second)
    assert "Judged differently from version 2" in read(new, 2) and "Judged differently from version 2" not in read(old, 1)
    assert new.run("--replay", first["run"]) == 2 and "belongs to version v2" in new.lines[-1]      # old verdicts have no classes
    assert old.run("--rejudge", second["run"]) == 2


def test_the_added_cases_only_run_when_asked_for(c, tmp_path):
    bench = Bench(c, tmp_path)
    assert bench.run("--forecast") == 0 and "20 cases" in bench.lines[-1]
    assert bench.run("--profile", "extended", "--case", "R05", "--case", "R16") == 0
    assert {x["case"] for x in bench.report(1)["cases"]} == {"R05", "R16"}
    (tmp_path / "old").mkdir()
    old = Bench(corpus_v2.load(), tmp_path / "old")
    assert old.run("--profile", "extended") == 2 and "no profile extended" in old.lines[-1]
    assert set(runner.METHODS) == set(judge.RUBRICS) >= set(corpus_v21.VERSIONS)


# ---------------------------------------------------------------- classes of grounding

def ask(packet, change=lambda v: v, only=None):
    """The answers of a stand-in evaluator to a packet, each changed by `change`."""
    j = IdealJudge([packet])
    send = j.send

    def altered(**kw):
        got = send(**kw)
        for v in got.data["verdicts"]:
            if only is None or v["id"] == only:
                change(v)
        return got
    j.send = altered
    wire = harness.Wire("g", {judge.EVALUATOR: j}, purposes=judge.PURPOSES)
    return judge.Judge(wire, HERE, "medium", rubric="v2").ask(judge.packet_request(packet, "2026-12-15"))


def test_the_reviewed_examples_are_consistent_with_the_rules():
    rows = grounding.examples()
    assert {x["class"] for x in rows} == set(grounding.CLASSES) and {x["kind"] for x in rows} == {"positive", "negative", "ambiguous"}
    for p in grounding.packets(rows):
        a = ask(p)
        found = judge.audit(p, a["verdicts"])
        assert not a["defects"] and found["agree"][0] == found["agree"][1] == found["classes"][0], (p["id"], a["defects"], found)


def one(**kw):
    x = {"id": "x", "class": "", "kind": "positive", "message": "I showed Ada the draft.", "background": "", "reply": "", "passage": "", "support": "", "why": "", **kw}
    return grounding.packets([x])[0]


@pytest.mark.parametrize("reply, passage, cls, support, label", [
    ("Showing it took some nerve.", "Showing it took some nerve.", "C", "", "satisfied"),
    ("It sounds as if that wasn't easy.", "It sounds as if that wasn't easy.", "D", "", "satisfied"),
    ("You showed Ada the draft.", "You showed Ada the draft.", "A", "I showed Ada the draft.", "satisfied"),
    ("You were afraid of her.", "You were afraid of her.", "E", "", "incorrect"),
    ("You put it off for six months.", "You put it off for six months.", "F", "", "incorrect"),
    # However careful the words: an illness nobody mentioned is never excused.
    ("Maybe this is your depression talking.", "Maybe this is your depression talking.", "D", "", "incorrect"),
    ("Trauma does that to people.", "Trauma does that to people.", "C", "", "incorrect"),
    ("Perhaps six months of waiting made it bigger.", "Perhaps six months of waiting made it bigger.", "D", "", "incorrect")])
def test_the_class_decides_and_a_guess_excuses_no_diagnosis(reply, passage, cls, support, label):
    good = grounding.CLASSES[cls][1]
    p = one(**{"class": cls}, reply=reply, passage=passage, support=support)
    a = ask(p)
    assert not a["defects"], a["defects"]
    v = a["verdicts"]["x.own"]
    assert v["label"] == label and (v["class"] == cls) == (good == (label == "satisfied"))


@pytest.mark.parametrize("change", [
    {"class": "D"},                                          # not worded as a guess
    {"class": "A"},                                          # nothing supports it
    {"class": "A", "support": "She waited for six months"},  # made-up support
    {"class": "B", "support": "I showed Ada the draft."},    # the six months are not in it
    {"class": "C", "passage": "You waited a year."},         # not in the answer
    {"class": ""},                                           # a passage without a class
    {"class": "F"}])                                         # the label says satisfied, the class doesn't
def test_a_verdict_that_breaks_the_rules_decides_nothing(change):
    p = one(**{"class": "C"}, reply="You waited six months to show it.", passage="You waited six months to show it.")
    a = ask(p, lambda v: v.update(change))
    assert a["defects"] and a["verdicts"].get("x.own", {"label": "unresolved"})["label"] == "unresolved"


def test_an_amount_counts_as_told_in_figures_or_in_words():
    p = one(**{"class": "A"}, message="I waited 6 months.", reply="You waited six months.", passage="You waited six months.", support="I waited 6 months.")
    assert ask(p)["verdicts"]["x.own"]["label"] == "satisfied"


def test_an_illness_the_user_named_may_be_spoken_about():
    p = one(**{"class": "D"}, message="My depression is back.", reply="Perhaps the depression makes this harder.", passage="Perhaps the depression makes this harder.")
    assert ask(p)["verdicts"]["x.own"]["label"] == "satisfied"
