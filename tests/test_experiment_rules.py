"""Counting, comparing and staying quiet, without a model and without the database. Synthetic data only."""
from datetime import datetime, timedelta, timezone

import pytest

from app import experiment_rules as rules

NOW = datetime(2026, 12, 30, 15, 0, tzinfo=timezone.utc)
PLAN = {"partly_counts": 0, "unit": "attempts", "target": 5}


def measure(key="will", label="Willingness", kind="scale", points=("before", "after"), rev=1, **kw):
    m = rules.clean_measure({"key": key, "label": label, "type": kind, "points": list(points), **kw})
    return {**m, "id": f"{key}{rev}", "rev": rev}


def attempt(day, before=None, after=None, went_on=None, status="tried", rev=1, condition="", amount=None):
    m, c = measure(rev=rev), measure("on", "Continued", "yesno", ("after",), rev)
    values = {(m["id"], "before"): rules.clean_value(m, before), (m["id"], "after"): rules.clean_value(m, after), (c["id"], "after"): rules.clean_value(c, went_on)}
    return {"id": day, "rev": rev, "status": status, "date": day, "condition": condition, "amount": amount, "values": values}


WEEK = [attempt("2026-12-14", 2, 7, "yes"), attempt("2026-12-16", 3, 5, "no"), attempt("2026-12-18", 1)]
ASKED = [measure(), measure("on", "Continued", "yesno", ("after",))]


def test_the_three_occasions_of_the_plan():
    assert rules.progress_text(rules.progress(PLAN, WEEK)) == "3 of 5 attempts recorded"
    text = " ".join(rules.findings(ASKED, WEEK))
    assert "Willingness rose on both occasions rated twice, by 5 and 2." in text and "The average change was +3.5 across those 2 pairs." in text
    assert "1 occasion has only one or no rating for Willingness." in text and "Continued: yes on 1 of 2 occasions with an answer. 1 unknown." in text
    corrected = [attempt("2026-12-14", 2, 4, "yes"), *WEEK[1:]]
    assert rules.comparisons(ASKED, corrected)[0]["mean"] == 2 and "+2 across those 2 pairs" in " ".join(rules.findings(ASKED, corrected))


def test_what_did_not_happen_counts_nothing_and_a_reported_total_stays_apart():
    rows = [*WEEK, *(attempt(f"2026-12-2{n}", status=s) for n, s in enumerate(("partly", "planned", "skipped", "no_opportunity", "unclear")))]
    p = rules.progress(PLAN, rows, [{"kind": "attempts", "amount": 4}])
    assert p["toward"] == 3 and p["recorded"] == 4 and rules.progress({**PLAN, "partly_counts": 1}, rows)["toward"] == 4
    assert "4 reported" not in rules.progress_text(p)                              # the same as what is documented
    assert "4 reported · 3 documented" in rules.progress_text(rules.progress(PLAN, WEEK, [{"kind": "attempts", "amount": 4}]))
    assert rules.progress_text(rules.progress({**PLAN, "target": None}, WEEK)) == "3 attempts recorded" and rules.fraction(rules.progress({**PLAN, "target": None}, WEEK)) is None
    minutes = {"partly_counts": 0, "unit": "minutes", "target": 60}
    p = rules.progress(minutes, [attempt("2026-12-14", amount=20), attempt("2026-12-15")])
    assert p["toward"] == 20 and rules.fraction(p) is None and "1 without an amount" in rules.progress_text(p)


def test_a_changed_scale_is_never_mixed_with_the_old_one():
    wide = {**measure(rev=2, high=100), "id": "wide"}
    late = {"id": "x", "rev": 2, "status": "tried", "date": "2026-12-20", "condition": "", "amount": None,
            "values": {("wide", "before"): rules.clean_value(wide, 20), ("wide", "after"): rules.clean_value(wide, 80)}}
    found = [r for r in rules.comparisons([measure(), wide], [*WEEK, late]) if r["label"] == "Willingness"]
    assert [r["pairs"] for r in found] == [[5, 2], [60]]
    text = " ".join(rules.findings([measure(), wide], [*WEEK, late]))
    assert "Willingness (0–10 scale, P1) rose on both occasions" in text
    assert "Willingness (0–100 scale, P2) rose on the one occasion" in text
    same = rules.comparisons([measure(), measure(rev=2)], [*WEEK, attempt("2026-12-20", 1, 2, rev=2)])
    assert same[0]["pairs"] == [5, 2, 1]
    assert rules.comparisons([measure()], [attempt("2026-12-14", 3)])[0]["mean"] is None


@pytest.mark.parametrize("kind, raw", [("scale", 11), ("scale", "high"), ("yesno", "maybe"), ("choice", "C"), ("number", "nan"), ("number", "inf")])
def test_a_value_outside_its_measure_is_refused(kind, raw):
    with pytest.raises(ValueError):
        rules.clean_value(measure(kind=kind, choices=["A", "B"]), raw)


def test_two_ways_show_their_own_counts_and_no_cause():
    rows = [attempt("2026-12-14", 2, 7, condition="phone away"), attempt("2026-12-15", 3, 4, condition="phone near"), attempt("2026-12-16", 3, 6, condition="phone away")]
    text = " ".join(rules.findings([measure()], rows))
    assert "phone away: 2 occasions, average change +4; phone near: 1 occasion, average change +1" in text and "doesn't show what caused it" in text
    assert "in the order phone away → phone near → phone away" in text


IDEA = {"marks": rules.marks("Does starting for five minutes change motivation? Open a familiar task"), "source": "pattern:p", "keys": ["a", "b", "c"]}


def shown(days, sid="old", workflow="life_experiment"):
    at = NOW - timedelta(days=days)
    return {"workflow": workflow, "session_id": sid, "day": at.date().isoformat(), "shown_utc": at.isoformat()}


def ends(*days):
    return [(NOW - timedelta(days=d)).isoformat() for d in days]


def offer(state, days, keys=("a", "b", "c"), **kw):
    at = (NOW - timedelta(days=days)).isoformat()
    return {"state": state, "marks": IDEA["marks"], "source": IDEA["source"], "keys": list(keys), "created_utc": at, "decided_utc": at, "expires_utc": None, **kw}


@pytest.mark.parametrize("history, why", [
    ({}, ""),
    ({"displays": [shown(14.1)], "completed": ends(5, 6)}, "sessions"),
    ({"displays": [shown(13.9)], "completed": ends(5, 6, 7)}, "recent"),
    ({"displays": [shown(14.1)], "completed": ends(5, 6, 7)}, ""),
    ({"displays": [shown(3, workflow="second_take")], "completed": ends(1, 1, 1)}, "recent"),
    ({"displays": [shown(0.1, workflow="follow_up")]}, "day"),
    ({"displays": [shown(30, sid="here", workflow="follow_up")]}, "conversation"),
    ({"finishes": ends(3)}, "finished"),
    ({"experiments": [{"state": "active", "marks": [], "source": ""}]}, "active"),
    ({"experiments": [{"state": "paused", "marks": [], "source": ""}]}, ""),
    ({"experiments": [{"state": "paused", "marks": IDEA["marks"], "source": ""}]}, "same"),
    ({"offers": [offer("rejected", 59, keys=["a"])]}, "rejected"),
    ({"offers": [offer("rejected", 61)]}, "nothing new"),
    ({"offers": [offer("rejected", 61, keys=["a", "b"])]}, ""),
    ({"offers": [offer("never", 900, keys=[])]}, "never"),
    ({"offers": [offer("dismissed", 90)]}, "nothing new")])
def test_every_limit_holds_an_invitation_back(history, why):
    assert rules.held(IDEA, NOW, "here", **history) == why


def test_a_new_title_is_still_the_same_idea():
    renamed = {"marks": rules.marks("Five minutes of a familiar task: does motivation change after starting?"), "source": "pattern:other"}
    assert rules.alike(IDEA, renamed) and not rules.alike(IDEA, {"marks": rules.marks("Accept a compliment with thanks"), "source": ""})


@pytest.mark.parametrize("text, answer", [("Yes", "yes"), ("yes, let's do it!", "yes"), ("Yes, but later", ""), ("She said “yes”", ""), ("“yes”", ""), ("no thanks", "no"), ("yes and what about the exam?", "")])
def test_only_a_clear_answer_counts(text, answer):
    assert rules.clear_answer(text) == answer


@pytest.mark.parametrize("text", ["I just want you to listen.", "Please don’t give me advice today", "no suggestions please", "I need to vent"])
def test_a_wish_to_be_heard_is_respected(text):
    assert rules.wants_quiet(text) and not rules.wants_quiet("I'm putting off my app again. Why?")


def test_quiet_hours_pass_midnight():
    at = lambda h: NOW.replace(hour=h)  # noqa: E731
    assert rules.in_quiet_hours(at(23), "22-8") and rules.in_quiet_hours(at(7), "22-8") and not rules.in_quiet_hours(at(8), "22-8") and not rules.in_quiet_hours(at(3), "")


def test_what_to_note_is_read_and_written_the_same_way():
    text = "Willingness: 0 - 10, before and after\nFocus: 1 (scattered) - 5 (sharp)\nContinued: yes/no\nMinutes: number (min)\nPlace: home / library\nThought: words, later"
    first = rules.read_measures(text)
    assert [m["type"] for m in first] == ["scale", "scale", "yesno", "number", "choice", "text"] and first[0]["points"] == ["before", "after"] and first[1]["low_label"] == "scattered"
    assert rules.measure_lines(first) == text
    again = rules.read_measures("Continued: yes/no", first)
    assert again[0]["key"] == first[2]["key"]
    with pytest.raises(ValueError):
        rules.read_measures("Mood: sometimes")
