"""Tag validation, topic levels and choosing excerpts (synthetic entries)."""
from datetime import date

import pytest

from app import recall, router
from app.personal_repo import Entry

TODAY = date(2026, 12, 20)
C = {"id": "c1", "name": "Career"}


def entries(n, size=300, **kw):
    return [Entry(f"e{i:02}", 1, f"Note {i} " + "w" * size, f"2025-{i % 12 + 1:02}-10", **kw) for i in range(n)]


def pick(items, level=1, message="hello", delivered=(), overview=None, **kw):
    return recall.select([{"context": C, "level": level, "entries": items, "overview": overview}], message, delivered,
                         TODAY, **kw)[0]


def test_tags_must_be_offered_and_are_capped():
    labels = {f"C{i}": f"id{i}" for i in range(1, 6)}
    assert recall.parse_tags({"tags": ["C2", "C3", "C2"]}, labels) == ["id2", "id3"]
    assert recall.parse_tags({"tags": []}, labels) == []
    assert len(recall.parse_tags({"tags": list(labels)}, labels)) == 3
    for bad in ({"tags": ["Career"]}, {"tags": "C1"}, {}, None, {"tags": [1]}):
        with pytest.raises(ValueError):
            recall.parse_tags(bad, labels)


def test_levels_count_the_last_five_user_turns():
    t = [{"c1"}, set(), set(), set()]
    assert recall.level("c1", [], "work") == 1
    assert recall.level("c1", t, "work") == 2
    assert recall.level("c1", t + [set()], "work") == 1                  # outside the window: starts again
    assert recall.level("c1", [{"c1"}] * 9, "work") == 3
    assert recall.level("c1", [], "It was like this after graduation, too.") == 3


def test_a_small_history_is_sent_whole_and_only_once():
    items = entries(3, 60)
    s = pick(items)
    assert len(s.refs) == 3 and s.more == 0
    again = pick(items, delivered=s.refs)
    assert again.refs == [] and "nothing new" in again.text


def test_a_quiet_topic_says_so():
    assert "nothing newer is recorded" in pick(entries(2, 60)).text
    assert "nothing is written" in pick([]).text


def test_a_long_history_starts_short_and_grows_by_unseen_pages():
    items = entries(30)
    one = pick(items)
    assert 0 < recall.tokens(one.text) <= recall.OVERVIEW_TOKENS + 60 and "not included" in one.text
    assert pick(items, delivered=one.refs).refs == []                     # level 1 doesn't creep forward
    two = pick(items, 2, delivered=one.refs)
    assert two.refs and not set(two.refs) & set(one.refs)
    three = pick(items, 3, delivered=one.refs + two.refs)
    assert three.refs and not set(three.refs) & set(one.refs + two.refs)


def test_overview_first_and_a_stale_one_is_not_used():
    view = {"overview": "Looking for work.", "version": 2, "stale": False}
    assert pick(entries(30), overview=view).refs == ["entry:overview-c1@2"]
    assert "Looking for work." not in pick(entries(30), overview={**view, "stale": True}).text


def test_named_dates_and_exceptions_are_found():
    items = entries(30) + [Entry("grad", 1, "After graduation nobody called back.", "2019-06"),
                           Entry("but", 1, "One graduation offer did come.", "2019-07", stance="contradict")]
    s = pick(items, 3, "It was like this after graduation, too.")
    assert "nobody called back" in s.text and "an exception" in s.text


def test_disputed_and_archived_entries_stay_out_and_tentative_ones_are_marked():
    items = [Entry("a", 1, "wrong", status="disputed"), Entry("b", 1, "old", status="archived"),
             Entry("c", 1, "maybe", status="tentative")]
    s = pick(items)
    assert "wrong" not in s.text and "old" not in s.text and "not confirmed" in s.text


@pytest.mark.parametrize("n", [1, 2, 3, 8])
def test_the_total_budget_holds_and_a_shared_event_is_sent_once(n):
    shared = Entry("shared", 1, "In every section", "2026-12-19")
    secs = [{"context": {"id": f"c{i}", "name": f"S{i}"}, "level": 3, "overview": None,
             "entries": [Entry(f"{i}-{e.id}", 1, e.text, e.date) for e in entries(20)] + [shared]} for i in range(n)]
    out = recall.select(secs, "work", (), TODAY)
    assert sum(ref.startswith("entry:shared") for s in out for ref in s.refs) == 1
    notes = sum(recall.tokens(line) for s in out for line in s.text.splitlines() if line.startswith("["))
    assert notes <= recall.TOTAL_TOKENS and all(s.refs for s in out)


def test_full_review_walks_in_date_order_and_admits_gaps():
    items = sorted(entries(80), key=lambda e: e.date)
    first = pick(items, 3, "Show me my full history here")
    assert "not the full history yet" in first.text
    second = pick(items, 3, "Show me my full history here", delivered=first.refs)
    assert second.refs and not set(first.refs) & set(second.refs)
    assert recall.tokens(first.text) <= recall.REVIEW_TOTAL_TOKENS + 60


@pytest.mark.parametrize("message,dot,goals", [
    ("Send this to Dot.", True, False), ("Don't send this to Dot.", False, False),
    ("My boss said “add it to my calendar” again.", False, False),
    ("My mother told me to put it on my calendar.", False, False),
    ("Please never delete my goal.", False, False), ("Add a goal: sleep earlier.", False, True)])
def test_rules_respect_negation_quotes_and_other_peoples_requests(message, dot, goals):
    r = router.rules(message, explicit_only=True)
    assert (r.dot, r.goals) == (dot, goals)
