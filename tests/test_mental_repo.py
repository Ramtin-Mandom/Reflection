"""The Mental State timeline (synthetic entries)."""
import json
import socket
from datetime import date, datetime, timedelta

import pytest

from app import db, deletion, mental_repo as mr, sessions_repo
from app.controller import Controller

NOW = datetime(2026, 5, 20, 21, 0).astimezone()


def test_opposite_feelings_on_one_day_survive_a_restart_and_missing_days_stay_blank(tmp_path):
    ctl = Controller(str(tmp_path))
    day, before = date.today().isoformat(), (date.today() - timedelta(days=2)).isoformat()
    ctl.add_check_in(day=day, time="08:00", emotions=[("Hopeless", 4)], words="A hard morning.")
    ctl.add_check_in(day=day, time="23:00", emotions=["Hopeful"], words="Plans with friends.")
    ctl.add_check_in(day=before, emotions=["Calm", "Lonely"])
    ctl.shutdown()
    ctl = Controller(str(tmp_path))
    try:
        days = ctl.mental_timeline(before, day)
        assert [[mr.feelings_text(e) for e in found] for _, found in days] == [
            ["Calm, Lonely"], [], ["Hopeless (4 of 5)", "Hopeful"]]
        assert mr.counts(days) == {"entries": 3, "days": 2, "of": 3}
        assert days[2][1][0]["distress"] is None                         # not asked, not guessed
    finally:
        ctl.shutdown()


def test_entries_can_be_backdated_corrected_and_deleted(conn):
    eid = mr.add(conn, day="2026-05-01", end_day="2026-05-07", words="A slow week", now=NOW)
    assert mr.get(conn, eid)["precision"] == "range"
    assert [len(e) for _, e in mr.timeline(conn, "2026-05-05", "2026-05-06")] == [1, 0]     # shown once
    mr.update(conn, eid, 1, day="2026-05-01", emotions=["Tired"], links=[("helped", "Sleeping early")], now=NOW)
    with pytest.raises(mr.Conflict):
        mr.update(conn, eid, 1, words="stale", now=NOW)
    e = mr.get(conn, eid)
    assert (e["words"], e["version"], e["links"]) == ("", 2, [("helped", "Sleeping early")])
    mr.delete(conn, eid)
    assert conn.execute("SELECT COUNT(*) FROM mental_emotions").fetchone()[0] == 0


@pytest.mark.parametrize("fields", [{}, {"day": "2026-06-01", "words": "x"}, {"time": "25:00", "words": "x"},
                                    {"energy": 9}, {"day": "2026-05-09", "end_day": "2026-05-01", "words": "x"}])
def test_empty_future_or_impossible_entries_are_refused(conn, fields):
    with pytest.raises(ValueError):
        mr.add(conn, now=NOW, **fields)


def test_ranges():
    assert mr.window("week", "2026-05-20") == ("2026-05-18", "2026-05-24")
    assert mr.window("month", "2026-12-20") == ("2026-12-01", "2026-12-31")


def test_only_recent_confirmed_entries_are_offered_and_never_the_safety_note(conn):
    for d in ("2026-05-01", "2026-05-15", "2026-05-16", "2026-05-17", "2026-05-18"):
        mr.add(conn, day=d, words=f"On {d}", safety_text="secret", safety_when="past", now=NOW)
    mr.add(conn, day="2026-05-19", words="a guess", source="conversation", status="tentative", now=NOW)
    mr.add(conn, day="2026-05-19", safety_text="only this", now=NOW)
    text = "\n".join(mr.excerpt(e) for e in mr.recent_for_sharing(conn, "2026-05-20"))
    assert text.count("On 2026") == 3 and "05-15" not in text and "secret" not in text and "guess" not in text


def test_deleting_a_chat_keeps_manual_check_ins(conn):
    sid = sessions_repo.create_session(conn, "Chat", "saved")
    mr.add(conn, words="mine", session_id=sid)
    mr.add(conn, words="from the chat", source="conversation", session_id=sid)
    assert deletion.preview(conn, conn, sid)["mental"] == 1
    deletion.delete_session(conn, conn, sid)
    assert [r["words"] for r in conn.execute("SELECT words FROM mental_entries")] == ["mine"]


def test_ordinary_exports_leave_the_timeline_out(tmp_path):
    ctl = Controller(str(tmp_path / "data"))
    try:
        ctl.add_check_in(emotions=["Sad"], words="zebra words")
        section = ctl.create_context("Career")
        ctl.add_observation([section], "An interview.", "2026-05")
        for fmt in ("json", "markdown"):
            out = tmp_path / f"e.{fmt}"
            ctl.export(str(out), fmt)
            text = out.read_text(encoding="utf-8")
            assert "zebra" not in text and "An interview." in text
        ctl.export_mental_state(str(tmp_path / "m.json"))
        assert json.loads((tmp_path / "m.json").read_text(encoding="utf-8"))["entries"][0]["words"] == "zebra words"
        ctl.backup(str(tmp_path / "b.db"))
        ctl.delete_check_in(ctl.mental_timeline(date.today().isoformat(), date.today().isoformat())[0][1][0]["id"])
        staged, problems = ctl.stage_restore(str(tmp_path / "b.db"))
        assert not problems
        ctl.apply_restore(staged)
        assert ctl.store.execute("SELECT words FROM mental_entries").fetchone()[0] == "zebra words"
    finally:
        ctl.shutdown()


def test_check_ins_and_support_notes_work_with_networking_disabled(tmp_path, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("network used")
    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    ctl = Controller(str(tmp_path))
    try:
        assert ctl.add_check_in(words="I want to die.")["danger"] is True
        assert ctl.add_check_in(emotions=["Calm"])["danger"] is False
        assert ctl.add_check_in(safety_text="A friend told me", safety_about="someone_else")["danger"] is False
        ctl.set_support_plan("Go for a walk", "My sister")
        assert ctl.support_plan() == {"steps": "Go for a walk", "contacts": "My sister"}
    finally:
        ctl.shutdown()


def test_the_wording_of_a_time_is_kept_shown_and_replaced_by_a_correction():
    conn = db.connect()
    eid = mr.add(conn, day="2026-05-20", time="12:00", time_text="By  noon", emotions=["Tired"], words="I was tired")
    part = mr.add(conn, day="2026-05-20", time_text="this morning", emotions=["Calm"])
    mr.add(conn, day="2026-05-20", time="09:30", emotions=["Proud"])
    assert [e["emotions"][0][0] for e in mr.entries(conn, "2026-05-20", "2026-05-20")] == ["Calm", "Proud", "Tired"]
    e = mr.get(conn, eid)
    assert mr.when_text(e).endswith("12:00 (“by noon”)") and "“by noon”" in mr.excerpt(e)
    assert mr.when_text(mr.get(conn, part)).endswith(", “this morning”")
    same = {"day": "2026-05-20", "time": "12:00", "words": "I was very tired"}
    mr.update(conn, eid, 1, **same)                                    # the form doesn't send the wording
    assert mr.get(conn, eid)["time_text"] == "By noon"
    mr.update(conn, eid, 2, **{**same, "time": "11:15"})
    assert mr.get(conn, eid)["time_text"] == ""
    assert '"time_text": "this morning"' in mr.export_json(conn, "x")
