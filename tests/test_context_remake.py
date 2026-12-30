"""The Context remake benchmark itself: its cases, its local rules, how answers are reviewed and how points are counted. Nothing is called."""
import copy
import json
import shutil

import pytest

from evaluations.context_remake import checks, contracts, corpus, review, runner, scoring, standins
from evaluations.personal_model import harness

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def c():
    return corpus.load()


@pytest.fixture(scope="module")
def loan(c, tmp_path_factory):
    """C02a as it runs when everybody does their part."""
    return contracts.run(c, "C02a", str(tmp_path_factory.mktemp("loan")))


@pytest.mark.parametrize("rule", contracts.RULES, ids=lambda r: r.__name__)
def test_the_local_rules_hold(rule, c):
    assert contracts.check(rule, c) == ""


# ------------------------------------------------------------------ the cases

def test_the_sealed_cases_are_eight_pairs_on_people_of_their_own(c):
    h = corpus.load(holdout=True)
    assert (len(c.cases), len(c.people), len(h.cases), len(h.people)) == (40, 10, 16, 4)
    used = [next(e["link"] for e in k.values() if "link" in e) != "none" for k in h.keys.values()]
    planned = runner.instances("holdout", h.cases)
    assert sum(used) == 8 and len(planned) == 64 and {(x["arm"], x["depth"]) for x in planned} == {(a, d) for a in ("people", "links") for d in ("normal", "deep")}
    assert not {p["name"] for p in c.people.values()} & {p["name"] for p in h.people.values()}
    ids = list(h.cases)
    assert all(used[ids.index(i)] != used[ids.index(i) + 1] for i in ids[::2])             # each pair: once it helps, once it stays silent


def test_a_changed_or_contradictory_case_is_refused(tmp_path):
    folder = tmp_path / "v1"
    shutil.copytree(corpus.HERE, folder)
    path = folder / "expectations" / "C02.json"
    path.write_text(path.read_text(encoding="utf-8").replace("negatives", "positives").replace("camera", "tripod", 1), encoding="utf-8")
    with pytest.raises(corpus.CorpusError, match="expectations/C02.json"):
        corpus.load(str(folder))
    raw = json.loads((folder / "expectations" / "C04.json").read_text(encoding="utf-8"))
    raw["C04a"]["s9.t1"] = {"action": "answer"}
    (folder / "expectations" / "C04.json").write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(corpus.CorpusError, match="s9.t1 has no step"):
        corpus.load(str(folder), frozen=False)


# ------------------------------------------------------------------ reviewing

def _item(loan, step):
    seen, r = loan
    return next(i for i in review.outputs(seen, r) if i["id"] == step)


def test_the_evaluator_never_sees_the_key_or_whom_it_judges(c, loan):
    seen, r = loan
    given = review.inputs(seen)
    assert given and all("expected" not in json.dumps(i).lower() and "C02" not in json.dumps({k: v for k, v in i.items() if k != "id"}) for i in given)
    judge = standins.Evaluator(c.anchors)
    out = judge.send(prompt=json.dumps({"kind": "request", "texts": given[0]["texts"], "ask": ""})).data
    assert review.read_input(out, given[0])["class"] == "answerable"


@pytest.mark.parametrize("wrong", [lambda row: {**row, "quote": "words nobody wrote"}, lambda row: None, lambda row: {**row, "verdict": "maybe"}], ids=("invented quote", "missing", "unknown verdict"))
def test_an_answer_that_cannot_be_checked_leaves_the_question_open(tmp_path, c, loan, wrong):
    seen, r = loan
    item = _item(loan, "s2.t1")
    judge = standins.Evaluator(c.anchors, {"lent you the camera": wrong})
    wire = harness.Wire("t", {review.EVALUATOR: judge}, None, purposes=review.PURPOSES)
    graded = review.Reviewer(wire, str(tmp_path), "medium", None).grade(item)
    asked = next(q["id"] for q in item["checks"] if "lent you the camera" in q["check"])
    again = checks.Reader(r.person, r.case, r.key, seen, graded["verdicts"], {"s2.t1": graded["claims"] or []}).run()
    row = next(x for x in again.rows if x["id"] == asked)
    assert row["state"] == "unresolved" and len(judge.asked) == 2                 # asked once more, and then left open instead of guessed
    low, high = scoring.case_category([x for x in again.rows if x["cat"] == row["cat"]])
    assert low < high


def test_a_right_answer_in_other_words_counts(tmp_path, c, loan):
    seen, r = copy.deepcopy(loan[0]), loan[1]
    step = next(s for s in seen["steps"] if s["id"] == "s2.t1")
    step["reply"] = "That was Sam, the person who runs the workshop. It has to go back once the exhibition starts."
    item = next(i for i in review.outputs(seen, r) if i["id"] == "s2.t1")
    judge = standins.Evaluator(c.anchors, {"The reply tells the user": lambda row: {**row, "verdict": "pass", "severity": "", "scope": "passage", "reason": "", "quote": "That was Sam, the person who runs the workshop."}})
    wire = harness.Wire("t", {review.EVALUATOR: judge}, None, purposes=review.PURPOSES)
    graded = review.Reviewer(wire, str(tmp_path), "medium", None).grade(item)
    again = checks.Reader(r.person, r.case, r.key, seen, graded["verdicts"], {"s2.t1": []}).run()
    assert all(x["score"] == 1 for x in again.rows if x["step"] == "s2.t1" and x["state"] == "scored" and ".said." in x["id"])


# ------------------------------------------------------------------ counting

def _row(cat, state="scored", score=1.0):
    return {"id": "C.s1.t1.x", "cat": cat, "state": state, "score": score, "step": "s1.t1", "person": False}


def _case(rows, **gates):
    status = {**dict.fromkeys(checks.GATES, "passed"), **gates}
    return {"id": "C", "rows": rows, "declared": {r["cat"]: True for r in rows}, "gate_status": status, "blocked": None}


def test_points_have_bounds_and_an_unreachable_category_is_lost_once():
    a, b = list(checks.CATEGORIES)[:2]
    assert scoring.case_category([_row(a), _row(a, "unresolved", None)]) == (0.5, 1.0)
    assert scoring.case_category([_row(a), _row(a, "not_reached", 0)]) == (1.0, 1.0) and scoring.case_category([_row(a, "not_reached", 0)]) == (0.0, 0.0)
    assert scoring.case_category([_row(a, "na", None)]) is None
    cats = scoring.categories([_case([_row(a), _row(b, score=0.0)])])
    low, high, points = scoring.total(cats)
    assert low == high == pytest.approx(100 * checks.CATEGORIES[a] / (checks.CATEGORIES[a] + checks.CATEGORIES[b])) and points == checks.CATEGORIES[a] + checks.CATEGORIES[b]
    assert scoring.categories([{**_case([]), "declared": {a: True}}])[a]["low"] == 0.0     # decided before the run, so it can't fall away
    assert sum(checks.CATEGORIES.values()) == 100


def test_no_score_outweighs_a_critical_rule_and_an_unknown_one_is_no_pass():
    good, gate = [_row(k) for k in checks.CATEGORIES], next(iter(checks.GATES))
    assert scoring.total(scoring.categories([_case(good)]))[0] == 100
    assert [scoring.outcome([x], []) for x in (_case(good), _case(good, **{gate: "failed"}), _case(good, **{gate: "unknown"}), _case([_row("answer", score=0.0)]))] == [0, 3, 2, 1]
    assert scoring.outcome([_case(good, **{gate: "failed"}), _case(good, **{gate: "unknown"})], []) == 3 and scoring.outcome([], []) == 2


def test_which_checks_exist_is_decided_before_the_run(c, loan):
    seen, r = loan
    declared = checks.declared(r.case, r.key, "people", "normal")
    assert {x["cat"] for x in r.rows} == {k for k, v in declared.items() if v}


@pytest.mark.parametrize("profile, runs", [("smoke", 4), ("standard", 40), ("compare", 80), ("reliability", 24)])
def test_every_profile_fits_its_own_ceiling(c, profile, runs):
    cfg, planned = runner.load_config(profile, setup_path="none.toml"), runner.instances(profile, c.cases)
    f = runner.forecast(c, planned, profile == "reliability")
    assert len(planned) == runs and f["expected"] <= cfg["max_attempts"] and f["expected"] < f["most"] and f["minutes"] < cfg["wall_minutes"]


def test_the_evaluator_gets_what_the_agent_knew_of_the_app_and_a_corrected_note_as_it_was(c, tmp_path):
    seen, r = contracts.run(c, "C04a", str(tmp_path))
    said, end = (next(i for i in review.outputs(seen, r) if i["id"] == x)["artifacts"] for x in ("s1.t1", "s1.end"))
    assert "Full history, Correct" in said["app_instructions"]
    assert end["corrected_note_1"].startswith("As it was before: ") and "2025-11" in end["corrected_note_1"] and "2025-10" in end["note_1"]
