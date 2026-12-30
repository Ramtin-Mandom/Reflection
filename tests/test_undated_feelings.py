"""Feelings the user told without saying when: kept, never given a day, in no count and in nothing that is shared, until the user adds
the date. Temporary storage, a fake sub-agent, synthetic text only."""
import gc
import json
import os
import sqlite3
import tkinter as tk
from datetime import timedelta

import pytest

from app import clock, db, mental_repo as mr
from app import session_extract as ex
from app.controller import Controller
from app.domain import Feeling
from fakes import FakeProvider, Helper, adapters, end_session, observe, seen, use_agents

pytestmark = pytest.mark.integration
TEA = "Elena says she feels like a failure and she is ashamed. I made her tea and felt calm the whole time."


def report(quote, *feelings, **kw):
    return {"source": "T1", "quote": quote, "feelings": list(feelings), "about": "me", "time": "past", "date": "", "certain": True, **kw}


def read(text, *reports):
    f = ex.freeze([{"id": "t1", "seq": 1, "role": "user", "text": text, "created_utc": "2026-05-20T15:00:00+00:00"}], [], [])
    return ex.parse_feelings({"reports": list(reports)}, f)


@pytest.mark.parametrize("date", ["", "2026-05-20", "2026-05-18"])      # the last two: a day the sub-agent made up
def test_the_users_calm_is_kept_and_the_friends_shame_is_not(date):
    found, checks = read(TEA, report("she feels like a failure and she is ashamed", "ashamed", about="someone_else", date=date),
                         report("I made her tea and felt calm the whole time.", "calm", date=date))
    [e] = found
    assert e["fields"]["emotions"] == ["Calm"] and e["fields"]["day"] == mr.UNKNOWN and "time" not in e["fields"]
    assert e["status"] == "confirmed" and e["turn_id"] == "t1"              # the feeling is certain, only its day isn't known
    assert checks.reasons == {"not_a_report": 1} and checks.unresolved == {"unknown_day": 1}


def test_someone_elses_feeling_called_the_users_stays_out():
    found, _ = read(TEA, report("she feels like a failure and she is ashamed", "ashamed"))
    assert found == []


@pytest.mark.parametrize("text, name, kw, day, extra", [
    ("I feel calm.", "calm", {"time": "now"}, "2026-05-20", {}),
    ("Yesterday I felt calm.", "calm", {"date": "2026-05-19"}, "2026-05-19", {}),
    ("In March I felt lonely.", "lonely", {"date": "2026-03"}, "2026-03-01", {"end_day": "2026-03-31"}),
    ("A few years ago I felt lonely.", "lonely", {"date": "2023"}, mr.UNKNOWN, {"time_text": "A few years ago"}),
    ("When I lived in Ghent I felt lonely.", "lonely", {}, mr.UNKNOWN, {"time_text": "When I lived"}),
    ("I looked at my payslip and felt ashamed.", "ashamed", {}, mr.UNKNOWN, {}),
    ("At my old job I was afraid of every meeting.", "afraid", {}, mr.UNKNOWN, {})])
def test_what_the_words_say_about_the_day_is_kept_and_nothing_else(text, name, kw, day, extra):
    [e], _ = read(text, report(text, name, **kw))
    assert e["fields"]["day"] == day and all(e["fields"].get(k) == v for k, v in extra.items())


def test_two_feelings_of_one_message_and_one_the_words_do_not_name():
    text = "I was proud and tired after the concert."
    [e], _ = read(text, report(text, "proud", "tired"))
    assert e["fields"]["emotions"] == ["Proud", "Tired"] and e["fields"]["day"] == mr.UNKNOWN
    found, _ = read("I washed the car.", report("I washed the car.", "content"))
    assert [x["status"] for x in found] == ["tentative"]                   # a reading: waits for the user, whatever its date


def test_distress_of_now_stays_a_feeling_of_today_beside_an_undated_one():
    text = "I feel anxious right now. When I lived in Ghent I felt lonely."
    found, _ = read(text, report("I feel anxious right now.", "anxious", time="now"), report("When I lived in Ghent I felt lonely.", "lonely"))
    assert [(e["fields"]["emotions"], e["fields"]["day"]) for e in found] == [(["Anxious"], "2026-05-20"), (["Lonely"], mr.UNKNOWN)]


def test_a_safety_concern_without_a_day_is_neither_lost_nor_made_harmless():
    [e], _ = read("I wanted to end my life once.", report("I wanted to end my life once.", time="unclear"))
    assert (e["fields"]["safety_when"], e["status"], e["fields"]["words"]) == ("unclear", "tentative", "")


# ---------------------------------------------------------------- stored

@pytest.fixture
def conn():
    c = db.connect()
    yield c
    c.close()


def test_an_undated_entry_is_on_no_day_until_it_gets_one(conn):
    today = clock.today().isoformat()
    eid = mr.add(conn, "conversation", day=mr.UNKNOWN, time="09:30", emotions=["Calm"], words="Calm the whole time.")
    mr.add(conn, day=today, emotions=["Sad"])
    e = mr.get(conn, eid)
    assert (e["day"], e["precision"], e["time"]) == (None, "unknown", "09:30") and e["recorded_utc"]
    days = mr.timeline(conn, (clock.today() - timedelta(days=30)).isoformat(), today)
    assert mr.counts(days)["entries"] == 1 and len(mr.recent_for_sharing(conn, today)) == 1
    assert mr.when_text(e) == "Date unknown, 09:30" and [x["id"] for x in mr.undated(conn)] == [eid]
    assert mr.exists_like(conn, mr.UNKNOWN, "Calm the whole time.", ["Calm"])
    exported = json.loads(mr.export_json(conn, "x"))["entries"]
    assert [x["day"] for x in exported] == [today, None] and exported[1]["precision"] == "unknown"
    mr.update(conn, eid, 1, day=today, time="09:30", emotions=["Calm"], words="Calm the whole time.")
    assert mr.undated(conn) == [] and mr.counts(mr.timeline(conn, today, today))["entries"] == 2
    assert mr.get(conn, eid)["precision"] == "time"
    mr.delete(conn, eid)
    assert mr.get(conn, eid) is None


def test_a_blank_day_still_means_today_and_a_period_needs_a_start(conn):
    assert mr.get(conn, mr.add(conn, emotions=["Calm"]))["day"] == clock.today().isoformat()
    with pytest.raises(ValueError):
        mr.add(conn, day=mr.UNKNOWN, end_day="2026-01-01", emotions=["Calm"])
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE mental_entries SET day = NULL")                # a day is only missing when the entry says so


def test_a_version_7_file_keeps_every_entry_and_its_parts(tmp_path):
    path = str(tmp_path / "reflection.db")
    c = db.connect(path)
    eid = mr.add(c, day="2026-05-20", time="09:00", emotions=[("Calm", 3)], words="Synthetic.", links=[("helped", "A walk")])
    cid = c.execute("INSERT INTO contexts(id, name, body, version, created_utc, updated_utc) VALUES('c', 'Team', '', 1, 'x', 'x')") and "c"
    c.execute("INSERT INTO personal_observations(id, text, precision, recorded_utc, updated_utc, stance, origin, status) "
              "VALUES('o', 'A note.', 'unknown', 'x', 'x', 'support', 'user_entry', 'confirmed')")
    c.execute("INSERT INTO observation_contexts VALUES('o', ?)", (cid,))
    c.commit()
    c.execute("PRAGMA foreign_keys = OFF")
    new = db._table_sql("mental_entries")
    old = new.replace("day TEXT CHECK((day IS NULL) = (precision = 'unknown')),", "day TEXT NOT NULL,").replace(", 'range', 'unknown'", ", 'range'")
    assert old != new
    db._rebuild(c, "mental_entries", old, [r["name"] for r in c.execute("PRAGMA table_info(mental_entries)")])
    c.execute("ALTER TABLE personal_observations DROP COLUMN superseded_by")
    c.execute("UPDATE meta SET value = '7' WHERE key = 'schema_version'")
    c.commit()
    c.close()
    c = db.connect(path)
    try:
        assert db.schema_version(c) == 10 and os.path.exists(path + ".v7.bak")
        e = mr.get(c, eid)
        assert (e["day"], e["time"], e["emotions"], e["links"]) == ("2026-05-20", "09:00", [("Calm", 3)], [("helped", "A walk")])
        assert c.execute("SELECT text, superseded_by FROM personal_observations").fetchone()[:] == ("A note.", None)
        assert c.execute("PRAGMA foreign_key_check").fetchall() == [] and c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert "mental_entries_day" in {r[1] for r in c.execute("PRAGMA index_list(mental_entries)")}
        mr.add(c, day=mr.UNKNOWN, emotions=["Sad"])
        mr.delete(c, eid)
        assert c.execute("SELECT COUNT(*) FROM mental_emotions").fetchone()[0] == 1       # deleting still takes the parts along
    finally:
        c.close()


# ---------------------------------------------------------------- through End session

@pytest.fixture
def env(tmp_path):
    main, helper = FakeProvider(), Helper()
    ctl = Controller(str(tmp_path), listener=lambda e: None, adapters=adapters(main, helper))
    use_agents(ctl)
    ctl.set_settings(feeling=Feeling.READY)
    ctl.set_pref("mental_helper", "1")
    yield ctl, helper, main
    ctl.shutdown()


def tea(request):
    return {"reports": [{**report("I made her tea and felt calm the whole time.", "calm", date="2026-12-15"), "source": request["messages"][0]["id"]}]}


def test_it_is_saved_named_on_the_summary_and_undone(env):
    ctl, helper, _ = env
    ctl.select_context(ctl.create_context("Friends"))
    ctl.write_journal(TEA)
    helper.found = {"feelings": tea, "observations": observe(seen("I made her tea", "Friends", "I made Elena tea."))}
    sid = end_session(ctl)
    [e] = ctl.undated_check_ins()
    assert e["emotions"] == [("Calm", None)] and e["session_id"] == sid
    assert ctl.commit_details(sid)["feelings"][0]["day"] is None
    assert "Calm" not in json.dumps([x.text for c in ctl.contexts() for x in ctl.section_history(c["id"])])     # nothing goes from there to a section
    ctl.undo_commit(sid)
    assert ctl.undated_check_ins() == []


def test_a_session_only_chat_keeps_it_off_the_disk_until_it_is_saved(env):
    ctl, helper, _ = env
    ctl.new_session(persistence="session_only")
    ctl.set_settings(feeling=Feeling.READY)
    ctl.write_journal(TEA)
    helper.found = {"feelings": tea}
    sid = end_session(ctl)
    assert ctl.undated_check_ins() == []
    ctl.save_pending_commit(sid)
    assert len(ctl.undated_check_ins()) == 1


def test_it_is_deleted_with_its_chat_and_never_shared(env):
    ctl, helper, main = env
    ctl.set_pref("mental_share", "1")
    ctl.write_journal(TEA)
    helper.found = {"feelings": tea}
    sid = end_session(ctl)
    assert mr.recent_for_sharing(ctl.store, clock.today().isoformat()) == []
    assert not [r for r in ctl.memory_index().records.values() if "calm" in r.words]
    ctl.delete_session(sid, keep_derived=False)
    assert ctl.undated_check_ins() == []


# ---------------------------------------------------------------- on the page

def test_the_page_shows_it_apart_and_takes_a_date(env):
    from app.ui.app_window import AppWindow
    ctl = env[0]
    eid = mr.add(ctl.store, "conversation", day=mr.UNKNOWN, emotions=["Calm"], words="Calm the whole time.")
    try:
        root = tk.Tk()
    except tk.TclError as e:
        pytest.skip(f"no display for Tk: {e}")
    root.withdraw()
    try:
        a = AppWindow(root, ctl)
        a.show_page("mental")
        page = next(p for p in a.pages.values() if type(p).__name__ == "MentalStatePage")

        def shown(w):
            return [str(c.cget("text")) for c in w.winfo_children() if "text" in c.keys()] + [x for c in w.winfo_children() for x in shown(c)]
        assert "Without a date" in shown(page.undated) and "Calm the whole time." not in shown(page.list)
        assert "0 entries" in page.range_lbl.cget("text")
        page._edit(eid)
        assert page.day.get() == ""
        page.save()                                                       # other changes don't force a date
        assert ctl.check_in(eid)["day"] is None
        page._edit(eid)
        page.day.insert(0, clock.today().isoformat())
        page.save()
        assert ctl.check_in(eid)["day"] == clock.today().isoformat() and shown(page.undated) == []
        assert "Calm the whole time." in shown(page.list)
    finally:
        root.destroy()
        gc.collect()
