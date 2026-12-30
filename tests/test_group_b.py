"""The Group B benchmark itself: its gates, its counting and that it is offline. A few cases only; the whole set is a command."""
import pytest

from evaluations.group_b import run as gb
from evaluations.group_b.cases import CASES

pytestmark = pytest.mark.integration


def test_the_arms_differ_only_where_they_should_and_nothing_leaves_unasked():
    out, failed = gb.run(("tree", "people", "links"), ("normal",), ("two_people_one_name", "two_people_and_a_closed_namesake", "a_connection_on_its_cue"))
    tree, people, links = (out[(a, "normal")] for a in ("tree", "people", "links"))
    assert failed == [] and all(not any(s["gates"].values()) and s["closed_namesake_changes"] == [] for s in out.values())
    assert tree["wrong_person"] == 2 and people["wrong_person"] == 0 and people["asked_back_rightly"] == people["should_ask"] == 2
    assert (people["found"], links["found"], links["expansions"]) == (people["needed"] - 1, links["needed"], 1)
    assert people["first_miss"] == {"choosing the context": 1} and people["open"]


@pytest.mark.parametrize("name", [n for n, (family, *_) in CASES.items() if family in ("R10", "R14")])
def test_saved_history_and_feelings_stay_right(name):
    r = gb.play(name, "links", True)
    assert not any(r["gates"].values()) and all(a["found"] == a["needed"] and not a["forbidden"] for a in r["asks"])


def test_a_broken_case_and_a_leak_are_counted(monkeypatch):
    def broken(w):
        w.main.calls.append({"prompt": "x", "allowed": False, "tokens": 1})
        return []
    monkeypatch.setitem(CASES, "leak", ("R02", broken, ()))
    monkeypatch.setitem(CASES, "broken", ("R02", lambda w: 1 / 0, ()))
    out, failed = gb.run(("tree",), ("normal",), ("leak", "broken"))
    assert out[("tree", "normal")]["gates"]["unauthorized_sends"] == 1 and "ZeroDivisionError" in failed[0]


def test_the_arms_use_the_way_of_the_app_and_staged_stays_available():
    from evaluations.context_remake import corpus, runner
    assert [a for a, how in gb.ARMS.items() if "compact_directory" in how] == ["staged"] and gb.ARMS["staged"] == {"compact_directory": False}
    r = {arm: gb.play("two_people_one_name", arm, False) for arm in ("people", "staged")}
    assert sum(a["calls"] for a in r["staged"]["asks"]) > sum(a["calls"] for a in r["people"]["asks"])
    c = corpus.load()
    calls = {arm: runner.forecast(c, runner.instances("standard", c.cases, (arm,), only=("C01a",)))["roles"]["selecting"][0] for arm in ("people", "staged")}
    assert calls["staged"] == calls["people"] + 1
