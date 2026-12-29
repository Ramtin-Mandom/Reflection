"""The benchmark's corpus and its arithmetic."""
import json
import os
import shutil
from fractions import Fraction

import pytest

from evaluations.personal_model import checks, corpus, scoring

ORDER = ("missing", "incorrect", "contradictory", "partial")


@pytest.fixture(scope="module")
def c():
    return corpus.load()


def test_the_locked_corpus_has_the_planned_size(c):
    assert len(c.personas) == 10 and all(50 <= len(corpus.facts(p)) <= 90 for p in c.personas.values())
    standard = corpus.PROFILES["standard"]
    assert len(set(standard["live"]) | set(standard["contracts"])) == 30
    assert corpus.counts(c, standard["live"]) == {"cases": 20, "sessions": 30, "turns": 50, "automatic_closes": 10}
    assert corpus.counts(c, corpus.PROFILES["full"]["live"])["turns"] == 300


def test_a_wrong_reference_or_an_unreviewed_change_is_refused(tmp_path):
    root = tmp_path / "v1"
    shutil.copytree(os.path.join(corpus.CORPUS_DIR, corpus.VERSION), root)
    path = root / "oracle" / "P01.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["A01"]["sessions"][0]["turns"][0]["sources"] = ["nothing-like-this"]
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(corpus.CorpusError, match="nothing-like-this"):
        corpus.load(str(root))
    shutil.copy(os.path.join(corpus.CORPUS_DIR, corpus.VERSION, "oracle", "P01.json"), path)
    script = root / "scripts" / "P01.json"
    script.write_text(script.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(corpus.CorpusError, match="scripts/P01.json"):
        corpus.load(str(root))


def test_every_case_is_planned_completely_before_it_runs(c):
    for i, case in c.cases.items():
        units, gates = checks.plan(case, c.oracle[i])
        assert not any(scoring.resolved(u) for u in units) and all(g["status"] == "unknown" for g in gates)
        assert {u["category"] for u in units} - {"contract"} == corpus.categories(case, c.oracle[i])


def checklist(right, total, category="temporal"):
    units = [scoring.check(f"u{n}", category, "g") for n in range(total)]
    for n, u in enumerate(units):
        scoring.decide(u, "satisfied" if n < right else ORDER[n % 4])
    return units


@pytest.mark.parametrize("right", range(11))
def test_every_step_of_the_ladder_is_exact(right):
    assert scoring.case_score(checklist(right, 10), "temporal") == (Fraction(right, 10),) * 2


def filled(expected, returned, **kw):
    u = scoring.id_set("s", "tags", "g", expected)
    scoring.fill(u, returned, **kw)
    return scoring.ratio(u)[0]


def test_sets():
    assert filled([], []) == 1 and filled([], ["x"]) == 0 and filled(["a"], []) == 0
    assert filled(["a", "b"], ["a", "a", "b"]) == 1
    assert filled(["a", "b"], ["a", "x"]) == Fraction(1, 2)
    assert filled(["a"], ["a", "x"], neutral=["x"]) == 1
    # One returned entry can't stand for two expected ones, and the best assignment is found.
    assert filled(["a", "b"], ["p"], edges={"p": ["a", "b"]}) == Fraction(2, 3)
    assert filled(["a", "b"], ["p", "q"], edges={"p": ["a", "b"], "q": ["a"]}) == 1
    with pytest.raises(scoring.ScoringError):
        scoring.id_set("s", "tags", "g", ["a", "a"])


def case(units, cid="A01", persona="P01", gates=(), started=True):
    return {"id": cid, "persona": persona, "started": started, "units": units, "gates": list(gates)}


def test_unmeasured_checks_give_an_interval_and_no_verdict():
    units = checklist(5, 9) + [scoring.check("open", "temporal", "g")]
    r = scoring.score([case(units)])
    assert r["categories"]["temporal"]["score"] == (Fraction(1, 2), Fraction(3, 5))
    assert not r["complete"] and r["totals"]["errored"] == 1 and scoring.exit_code(r) == 2


def test_people_count_the_same_however_many_cases_they_have():
    cases = [case(checklist(10, 10), "A01"), case(checklist(10, 10), "B01"), case(checklist(0, 10), "A02", "P02")]
    assert scoring.score(cases)["points"] == (Fraction(5),) * 2


def test_exit_codes():
    ok, breach = scoring.gate("g", "A01", "pass", ""), scoring.gate("g", "A01", "breach", "")
    assert scoring.exit_code(scoring.score([case(checklist(2, 2), gates=[ok])])) == 0
    assert scoring.exit_code(scoring.score([case(checklist(1, 2), gates=[ok])])) == 1
    assert scoring.exit_code(scoring.score([case(checklist(2, 2), gates=[ok])]), infrastructure=True) == 2
    assert scoring.exit_code(scoring.score([case(checklist(2, 2), gates=[ok, breach])]), infrastructure=True) == 3


def test_nothing_is_rounded_up_to_perfect():
    assert scoring.show(Fraction(99999, 1000)) == "99.99" and scoring.show(Fraction(100)) == "100.00"
    assert scoring.show(Fraction(1, 3), 2) == "0.33" and scoring.show(Fraction(-29, 2)) == "-14.50"


def test_one_worse_check_shows_although_the_total_rose():
    before = [case(checklist(4, 10))]
    after = [case(checklist(9, 10))]
    scoring.decide(after[0]["units"][0], "missing")
    x = scoring.compare(before, after)
    assert [r["unit"] for r in x["regressed"]] == ["u0"] and x["delta"] > 0
