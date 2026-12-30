"""End session through the controller: review, the jobs, partial failure, the second round, recovery and Mental State.
Temporary on-disk storage, a fake provider for each role, synthetic text only."""
import json
import threading
import time

import pytest

from app import db, providers, session_commit
from app.controller import Controller
from app.domain import Feeling
from fakes import (FakeProvider, Helper, adapters, end_session, observe, run_processing, seen, settle, summary,
                   use_agents)

pytestmark = pytest.mark.integration
BOOKED = "I booked the exam this morning."


@pytest.fixture
def env(tmp_path):
    main, helper, events = FakeProvider(), Helper(), []
    ctl = Controller(str(tmp_path), listener=events.append, adapters=adapters(main, helper))
    use_agents(ctl)
    ctl.set_settings(feeling=Feeling.READY)
    yield ctl, helper, events
    ctl.shutdown()


def world(ctl):
    study = ctl.create_context("Study", "Second year.")
    gid = ctl.add_goal("Practice twice a week", [study], milestones=[{"title": "Open the practice sheet"}])
    ctl.select_context(study)
    return study, gid


def texts(ctl, cid):
    return [e.text for e in ctl.section_history(cid) if e.source != "context"]


def test_nothing_is_sent_before_the_review_and_the_result_is_saved_at_once(env):
    ctl, helper, events = env
    study, gid = world(ctl)
    ctl.create_context("Private", "Not selected.")
    ctl.write_journal("I opened the practice sheet. Starting small works for me.")
    helper.found = {"summary": summary("You opened the practice sheet.", goals=[
        {"goal": "G1", "note": "Did the first question.", "met": ["M1"]}]),
        "observations": observe(seen("Starting small works for me.", "Study", category="strategy"))}
    ctl.end_session()
    settle(ctl)
    sid = ctl.current.id
    p = ctl.processing_for(sid)
    assert events[-1].kind == "session_review" and p.state == "review" and helper.calls == []
    assert [j.purpose for j in p.jobs] == ["summary", "observations"]
    assert json.loads(p.jobs[1].text)["sections"] == {"C1": "Study"}             # only the selected context is named
    assert "Second year." not in "".join(j.text for j in p.jobs)                 # its text isn't part of it
    ctl.approve_processing(sid, {"summary", "observations"}, compare=False)
    settle(ctl)
    assert events[-1].kind == "review_ready" and events[-1].data["committed"] is True
    assert sorted(c["prompt"] for c in helper.calls) == sorted(j.text for j in p.jobs)      # exactly what was reviewed, side by side
    assert all(c["create"] and not c["web_search"] for c in helper.calls) and len({c["cid"] for c in helper.calls}) == 2
    assert texts(ctl, study) == ["Starting small works for me."] and ctl.context(study)["version"] == 1
    assert [e["note"] for e in ctl.progress(gid)] == ["Did the first question."] and ctl.goal_progress(gid)["all_met"]
    assert {c["purpose"]: c["status"] for c in ctl.helper_log(sid)} == {"summary": "answered",
                                                                        "observations": "answered"}
    ctl.undo_commit(sid)
    assert texts(ctl, study) == [] and ctl.progress(gid) == [] and ctl.session(sid)["summary"]


def test_only_the_allowed_jobs_run(env):
    ctl, helper, _ = env
    world(ctl)
    ctl.write_journal(BOOKED)
    sid = end_session(ctl, {"summary"})
    assert len(helper.asked("summary")) == 1 and helper.asked("observations") == []
    assert ctl.last_commit(sid)["record"]["jobs"] == {"summary": "done", "observations": "skipped"}
    with pytest.raises(ValueError):
        ctl.approve_processing(sid, {"summary"})                                 # it is over


def test_continuing_covers_only_the_new_turns(env):
    ctl, helper, _ = env
    study, _ = world(ctl)
    ctl.write_journal("First topic: the practice sheet.")
    helper.found = {"summary": summary("Part one."), "observations": observe(seen("the practice sheet", "Study"))}
    sid = end_session(ctl)
    ctl.continue_session(sid)
    ctl.write_journal("Second topic: sleep.")
    helper.found = {"summary": summary("Part two.")}
    end_session(ctl)
    sent = json.dumps(helper.asked("summary")[-1])
    assert "Second topic" in sent and "First topic" not in sent
    assert ctl.session(sid)["summary"] == "Part one.\n\nPart two." and texts(ctl, study) == ["the practice sheet"]
    calls = len(helper.calls)
    ctl.continue_session(sid)
    end_session(ctl)                                                             # nothing new: no call, nothing added
    assert len(helper.calls) == calls and ctl.session(sid)["state"] == "reviewed"


def test_one_failed_job_keeps_the_others_and_is_retried_alone(env):
    ctl, helper, events = env
    study, _ = world(ctl)
    ctl.write_journal(BOOKED)
    helper.found = {"observations": observe(seen(BOOKED, "Study")), "summary": providers.ProviderError("unknown", "slow")}
    sid = end_session(ctl)
    p = ctl.processing_for(sid)
    assert events[-1].data["code"] == "partial" and p.failed == {"summary": "unknown"} and texts(ctl, study) == []
    helper.found["summary"] = summary("You booked it.")
    ctl.retry_processing(sid)
    settle(ctl)
    assert len(helper.asked("observations")) == 1 and helper.asked("summary")[0] == helper.asked("summary")[1]
    run_processing(ctl, sid)                                                     # the second round, skipped
    assert ctl.session(sid)["summary"] == "You booked it." and texts(ctl, study) == [BOOKED]


def test_finishing_without_the_failed_job_says_so(env):
    ctl, helper, _ = env
    study, _ = world(ctl)
    ctl.write_journal(BOOKED)
    helper.found = {"observations": {"wrong": 1}, "summary": summary("You booked it.")}
    sid = end_session(ctl)
    assert ctl.processing_for(sid).failed == {"observations": "malformed"}
    ctl.finish_processing(sid)
    assert ctl.last_commit(sid)["record"]["jobs"]["observations"] == "failed"
    assert ctl.store.execute("SELECT status FROM session_logs").fetchone()[0] == "partial"


def test_returning_to_the_chat_drops_a_late_answer(env):
    ctl, helper, _ = env
    study, _ = world(ctl)
    ctl.write_journal(BOOKED)
    helper.found = {"observations": observe(seen(BOOKED, "Study"))}
    helper.block = threading.Event()
    ctl.end_session()
    sid = ctl.current.id
    ctl.approve_processing(sid, {"summary", "observations"})
    ctl.return_to_chat(sid)
    helper.block.set()
    settle(ctl)
    assert ctl.session(sid)["state"] == "open" and ctl.last_commit(sid) is None and texts(ctl, study) == []


def test_stop_then_write_it_myself(env):
    ctl, helper, events = env
    study, _ = world(ctl)
    ctl.write_journal(BOOKED)
    helper.block = threading.Event()
    ctl.end_session()
    sid = ctl.current.id
    ctl.approve_processing(sid, {"summary", "observations"})
    time.sleep(0.05)
    ctl.review_job.cancel()
    settle(ctl)
    assert events[-1].data["code"] == "stopped" and ctl.review_job is None and ctl.session(sid)["state"] == "ended"
    ctl.write_summary_myself(sid, "I wrote this myself.")
    assert ctl.session(sid)["summary"] == "I wrote this myself." and texts(ctl, study) == []


def test_without_a_sub_agent_the_session_still_ends(env):
    ctl, helper, events = env
    world(ctl)
    ctl.set_profile("sub", "")
    ctl.write_journal(BOOKED)
    ctl.end_session()
    sid = ctl.current.id
    assert events[-1].data["code"] == "no_agent" and "sub-agent" in events[-1].data["message"]
    ctl.close_without_summary(sid)
    assert ctl.session(sid)["state"] == "reviewed" and helper.calls == []


def test_a_failed_write_keeps_the_answers_and_saves_them_once(env):
    ctl, helper, events = env
    study, _ = world(ctl)
    ctl.write_journal(BOOKED)
    helper.found = {"observations": observe(seen(BOOKED, "Study"))}
    ctl.store.execute("CREATE TRIGGER full BEFORE INSERT ON session_commits BEGIN SELECT RAISE(ABORT, 'disk full'); END")
    sid = end_session(ctl)
    assert events[-1].data["message"] == "disk full" and texts(ctl, study) == []
    ctl.store.execute("DROP TRIGGER full")
    calls = len(helper.calls)
    ctl.save_processing(sid)
    assert len(helper.calls) == calls and texts(ctl, study) == [BOOKED]


def test_deleting_the_session_stops_its_jobs(env):
    ctl, helper, _ = env
    study, _ = world(ctl)
    ctl.write_journal(BOOKED)
    helper.block = threading.Event()
    ctl.end_session()
    sid = ctl.current.id
    ctl.approve_processing(sid, {"summary"})
    ctl.delete_session(sid)
    settle(ctl)
    assert ctl.processing == {} and ctl.session(sid) is None


def test_deleting_a_chat_removes_what_only_it_supported(env):
    ctl, helper, _ = env
    study, gid = world(ctl)
    for keep in (False, True):
        ctl.new_session()
        ctl.select_context(study)
        ctl.write_journal(f"Writing first thing helps, {keep}.")
        helper.found = {"summary": summary(goals=[{"goal": "G1", "note": f"Wrote first {keep}", "met": []}]),
                        "observations": observe(seen(f"Writing first thing helps, {keep}.", "Study"))}
        sid = end_session(ctl)
        assert len(ctl.deletion_preview(sid)["derived_only"]) == 1 + (texts(ctl, study) != [])
        ctl.delete_session(sid, keep_derived=keep)
    assert [e["note"] for e in ctl.progress(gid)] == ["Wrote first True"]
    assert texts(ctl, study) == ["Writing first thing helps, True."]


# ---------------------------------------------------------------- the second round

def compared(action):
    def answer(request):
        return {"decisions": [{"new_id": n["id"], "action": action, "earlier_id": request["earlier"][0]["id"]}
                              for n in request["new"]]}
    return answer


def test_earlier_entries_leave_only_after_a_second_review(env):
    ctl, helper, events = env
    study, _ = world(ctl)
    ctl.add_observation([study], "Interviews always make me nervous.", "2024-05-01")
    ctl.write_journal("Interviews made me nervous again today.")
    helper.found = {"observations": observe(seen("Interviews made me nervous again today.", "Study")),
                    "compare": compared("support"), "overviews": lambda r: {"overviews": [
                        {"section": "S1", "text": "Interviews make me nervous.", "sources": ["N1", "N2"]}]}}
    ctl.end_session()
    sid = ctl.current.id
    run_processing(ctl, sid, more=None)
    p = ctl.processing_for(sid)
    assert p.state == "review_more" and events[-1].kind == "session_review" and texts(ctl, study) == [
        "Interviews always make me nervous."]
    assert not any("always make me" in c["prompt"] for c in helper.calls)        # not sent yet
    ctl.approve_more(sid, {"compare", "overviews"})
    settle(ctl)
    assert ctl.section_overview(study)["overview"] == "Interviews make me nervous."
    [item] = ctl.section_items(study)
    assert item["count"] == 2 and item["status"] == "tentative"
    ctl.undo_commit(sid)
    assert ctl.section_overview(study) is None and ctl.section_items(study) == []
    assert texts(ctl, study) == ["Interviews always make me nervous."]


def test_stopping_or_skipping_the_second_round_keeps_the_first(env):
    ctl, helper, events = env
    study, _ = world(ctl)
    ctl.write_journal(BOOKED)
    helper.found = {"observations": observe(seen(BOOKED, "Study"))}
    ctl.end_session()
    sid = ctl.current.id
    run_processing(ctl, sid, more=None)
    helper.block = threading.Event()
    ctl.approve_more(sid, {"overviews"})
    time.sleep(0.05)
    ctl.review_job.cancel()
    settle(ctl)
    assert ctl.processing_for(sid).state == "review_more" and events[-1].kind == "session_review"
    ctl.approve_more(sid, ())
    assert texts(ctl, study) == [BOOKED] and ctl.section_overview(study) is None


def test_a_wording_the_user_corrected_or_rejected_does_not_come_back(env):
    ctl, helper, _ = env
    study, _ = world(ctl)
    corrected = ctl.add_observation([study], "I hate exams.", "2024-05-01")
    ctl.correct_observation(corrected, "I dislike oral exams.")
    disputed = ctl.add_observation([study], "I give up easily.")
    ctl.set_observation_status(disputed, "disputed")
    ctl.write_journal("I hate exams. I give up easily.")
    helper.found = {"observations": observe(seen("I hate exams.", "Study"), seen("I give up easily.", "Study"))}
    sid = end_session(ctl)
    assert sorted(texts(ctl, study)) == ["I dislike oral exams.", "I give up easily."]
    assert ctl.last_commit(sid)["record"]["left_out"] == 2


# ---------------------------------------------------------------- what a section is called, and what is lost

def raw(*items):
    """An answer that calls the sections what `items` say, whatever their labels are."""
    return {"observations": [{"source": "T1", **i} for i in items]}


def while_running(ctl, helper, change):
    """Ends the session and changes something while the sub-agent is still reading."""
    helper.block = threading.Event()
    ctl.end_session()
    sid = ctl.current.id
    ctl.approve_processing(sid, {"summary", "observations"})
    change()
    helper.block.set()
    settle(ctl)
    run_processing(ctl, sid)
    return sid


def test_a_section_called_by_its_name_keeps_the_observation(env):
    ctl, helper, _ = env
    study, _ = world(ctl)
    sport = ctl.create_context("Sport", "")
    ctl.select_context(sport)
    ctl.write_journal("I ran to the exam and arrived calm.")
    helper.found = {"observations": raw(seen("I ran to the exam", ["study ", "C2", "Study"]))}
    sid = end_session(ctl)
    entry = ctl.last_commit(sid)["record"]["observations"][0]
    assert set(ctl.observation(entry)["context_ids"]) == {study, sport}
    checks = ctl.last_commit(sid)["record"]["checks"]["observations"]
    assert (checks["received"], checks["accepted"], checks["normalized_references"], checks["partially_resolved"]) == (1, 1, 2, 0)


def test_a_section_renamed_meanwhile_is_still_the_same_one(env):
    ctl, helper, _ = env
    study, _ = world(ctl)
    ctl.write_journal(BOOKED)
    helper.found = {"observations": raw(seen(BOOKED, "Study"))}
    while_running(ctl, helper, lambda: ctl.update_context(study, name="University"))
    assert texts(ctl, study) == [BOOKED] and ctl.context(study)["name"] == "University"


def test_a_section_deleted_meanwhile_takes_no_entry_and_the_record_says_so(env):
    ctl, helper, _ = env
    study, _ = world(ctl)
    sport = ctl.create_context("Sport", "")
    ctl.select_context(sport)
    ctl.write_journal(BOOKED + " I also ran.")
    helper.found = {"observations": raw(seen(BOOKED, ["C1", "C2"]), seen("I also ran.", "Sport"))}
    sid = while_running(ctl, helper, lambda: ctl.delete_context(sport))
    record = ctl.last_commit(sid)["record"]
    assert texts(ctl, study) == [BOOKED] and record["skipped"] == ["an entry whose context was deleted"]
    assert record["checks"]["commit"]["rejection_reasons"] == {"stale_reference": 1} and record["checks"]["commit"]["partially_resolved"] == 1
    assert record["unresolved"] == [{"id": record["observations"][0], "references": 1}]


def test_an_answer_of_which_nothing_is_usable_is_a_failure_that_can_be_tried_again(env):
    ctl, helper, events = env
    study, _ = world(ctl)
    ctl.create_context("Diary", "Not selected.")
    ctl.write_journal(BOOKED)
    helper.found = {"observations": raw(seen(BOOKED, "Diary"), seen("I never said this.", "Study"))}
    sid = end_session(ctl)
    p = ctl.processing_for(sid)
    assert p.state == "partial" and p.failed == {"observations": "rejected"} and events[-1].data["code"] == "partial"
    assert p.draft.checks["observations"].to_json()["rejection_reasons"] == {"quote_not_found": 1, "unauthorized_section_reference": 1}
    assert "Diary" not in helper.calls[-1]["prompt"] + json.dumps(helper.calls[-1]["schema"])      # its name was never told
    helper.found = {"observations": observe(seen(BOOKED, "Study"))}
    ctl.retry_processing(sid)
    settle(ctl)
    run_processing(ctl, sid)
    record = ctl.last_commit(sid)["record"]
    assert texts(ctl, study) == [BOOKED] and record["jobs"]["observations"] == "done" and record["left_out"] == 0


def test_saving_without_the_rejected_part_keeps_its_reasons(env):
    ctl, helper, _ = env
    study, _ = world(ctl)
    ctl.write_journal(BOOKED)
    helper.found = {"observations": raw(seen(BOOKED, "Kitchen"))}
    sid = end_session(ctl)
    ctl.finish_processing(sid)
    record = ctl.last_commit(sid)["record"]
    assert record["jobs"] == {"summary": "done", "observations": "failed"} and texts(ctl, study) == []
    assert record["checks"]["observations"]["rejection_reasons"] == {"unknown_section_reference": 1} and record["left_out"] == 1


def test_what_is_left_out_on_purpose_is_no_failure(env):
    ctl, helper, _ = env
    study, _ = world(ctl)
    ctl.write_journal("I want to kill myself.")
    helper.found = {"observations": raw(seen("I want to kill myself.", "Study"))}
    sid = end_session(ctl)
    record = ctl.last_commit(sid)["record"]
    assert record["jobs"]["observations"] == "done" and texts(ctl, study) == []
    assert record["checks"]["observations"]["rejection_reasons"] == {"sensitive_information_excluded": 1}


def test_a_session_that_changed_or_a_failed_write_names_its_reason(env, monkeypatch):
    ctl, helper, events = env
    world(ctl)
    ctl.write_journal(BOOKED)
    monkeypatch.setattr(session_commit, "_close", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    end_session(ctl)
    assert events[-1].kind == "review_failed" and events[-1].data["reason"] == "persistence_failure"
    assert session_commit.CommitConflict.code == "commit_conflict"


# ---------------------------------------------------------------- storage and Mental State

def test_a_session_only_chat_asks_before_anything_reaches_the_disk(env, tmp_path):
    ctl, helper, events = env
    study = ctl.create_context("Study", "Second year.")
    ctl.set_pref("mental_record", "1")
    ctl.new_session("session_only")
    ctl.select_context(study)
    ctl.set_settings(feeling=Feeling.TIRED)
    ctl.write_journal("Short walks help me reset.")
    helper.found = {"observations": observe(seen("Short walks help me reset.", "Study"))}
    sid = end_session(ctl)
    assert events[-1].data["committed"] is False and len(ctl.pending_commit(sid).observations) == 1
    disk = db.connect(str(tmp_path / "reflection.db"))
    counted = ("sessions", "turns", "helper_calls", "session_logs", "session_commits")
    personal = ("personal_observations", "mental_entries")

    def rows(tables):
        return [disk.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables]
    assert rows(counted) == [0] * 5 and rows(personal) == [0, 0]
    ctl.save_pending_commit(sid)
    assert rows(counted) == [0] * 5 and rows(personal) == [1, 1] and texts(ctl, study) == ["Short walks help me reset."]
    disk.close()


def feelings_of(ctl):
    return [(e["source"], e["status"], [n for n, _ in e["emotions"]]) for _, found in
            ctl.mental_timeline("2020-01-01", "2020-01-01") + ctl.mental_timeline(TODAY, TODAY) for e in found]


TODAY = time.strftime("%Y-%m-%d")


def test_mental_state_is_untouched_unless_the_user_turned_it_on(env):
    ctl, helper, _ = env
    world(ctl)
    ctl.write_journal("I feel sad about the exam.")
    ctl.end_session()
    assert [j.purpose for j in ctl.processing_for(ctl.current.id).jobs] == ["summary", "observations"]
    run_processing(ctl, ctl.current.id)
    assert feelings_of(ctl) == []


def test_feelings_from_a_session_land_on_the_timeline_and_doubt_waits(env):
    ctl, helper, _ = env
    world(ctl)
    ctl.set_pref("mental_record", "1")
    ctl.set_pref("mental_helper", "1")
    ctl.write_journal("I feel sad about the exam. I cried a lot.")
    ctl.write_journal("The library closes at nine.")

    def reports(request):
        assert [m["text"] for m in request["messages"]] == ["I feel sad about the exam. I cried a lot."]
        base = {"source": request["messages"][0]["id"], "about": "me", "time": "now", "date": "", "certain": True}
        return {"reports": [{**base, "quote": "I feel sad about the exam.", "feelings": ["sad"]},
                            {**base, "quote": "I cried a lot.", "feelings": ["grief"]}]}
    helper.found = {"feelings": reports}
    sid = end_session(ctl)
    assert sorted(feelings_of(ctl)) == [("conversation", "confirmed", ["Sad"]), ("conversation", "tentative", ["Grief"]),
                                        ("session_feeling", "confirmed", ["Ready"])]
    ctl.continue_session(sid)
    ctl.write_journal("One more line.")
    end_session(ctl)
    assert len(feelings_of(ctl)) == 3                                            # the same choice isn't added again


def test_a_yapping_session_writes_nothing(env):
    ctl, helper, _ = env
    ctl.set_pref("mental_record", "1")
    ctl.new_session()
    ctl.set_mode("yapping")
    ctl.write_journal("I feel sad about how the Republic fell.")
    ctl.end_session()
    settle(ctl)
    assert ctl.session()["state"] == "reviewed" and helper.calls == [] and feelings_of(ctl) == []
    assert ctl.store.execute("SELECT COUNT(*) FROM session_commits").fetchone()[0] == 0


def test_a_chat_reply_does_not_wait_for_end_session(env):
    ctl, helper, events = env
    world(ctl)
    ctl.write_journal(BOOKED)
    helper.block = threading.Event()
    ctl.end_session()
    first = ctl.current.id
    ctl.approve_processing(first, {"summary"})
    ctl.new_session()
    ctl.set_settings(feeling=Feeling.READY)
    ctl.set_profile("sub", "")
    ctl.set_route("remote")
    ctl.prepare_remote("Hello there.")
    end = time.time() + 5
    while time.time() < end and not any(e.kind == "reply" for e in events):
        ctl.jobs.drain()
        if ctl.prepared:
            ctl.approve_remote()
        time.sleep(0.01)
    assert ctl.turns()[-1]["role"] == "assistant" and ctl.session(first)["state"] == "ended"
    helper.block.set()
    settle(ctl)
    assert ctl.session(first)["state"] == "reviewed"


# ---------------------------------------------------------------- safety, privacy and other devices

def reported(**kw):
    """The sub-agent claims a present feeling of the user's for every message it got."""
    def answer(request):
        return {"reports": [{"source": m["id"], "quote": m["text"], "feelings": ["sad"], "about": "me", "time": "now",
                             "date": "", "certain": True, **kw} for m in request["messages"]]}
    return answer


@pytest.mark.parametrize("text, expected", [
    ("Last year I wanted to kill myself.", "past"),                     # historical: never read as now
    ("Years ago I wanted to kill myself.", "past"),                     # kept without a date, never as something of today
    ("I want to hurt myself tonight.", "now"),
    ("My friend said she wants to die.", None),                         # someone else's words
    ('The song goes "I want to die" and I like it.', None),
    ("I don't want to hurt myself.", None),
    ("Everything feels like too much for me.", "unclear"),              # unclear distress stays a question
])
def test_safety_language_is_never_recorded_as_a_confirmed_fact(env, text, expected):
    ctl, helper, _ = env
    study, _ = world(ctl)
    ctl.set_pref("mental_record", "1")
    ctl.set_pref("mental_helper", "1")
    ctl.write_journal(text)
    past = {"time": "past", "date": str(int(TODAY[:4]) - 1)} if "ago" in text or "Last" in text else {}
    helper.found = {"feelings": reported(**past), "observations": observe(seen(text, "Study"))}
    end_session(ctl)
    found = ctl.store.execute("SELECT * FROM mental_entries WHERE source = 'conversation'").fetchall()
    assert len(found) == (expected is not None)
    for e in found:
        assert e["status"] == "tentative"                               # the user confirms or deletes it
        if expected == "unclear":
            assert e["words"] == text and not e["safety_text"]
        else:                                                           # only in the restricted field
            assert e["safety_when"] == expected and e["words"] == "" and texts(ctl, study) == []


def test_check_ins_never_reach_the_jobs_or_the_sections(env, tmp_path):
    ctl, helper, _ = env
    study, _ = world(ctl)
    ctl.add_check_in(emotions=["Sad"], words="A heavy private morning.", safety_text="A private safety note",
                     safety_when="past")
    ctl.set_pref("mental_record", "1")
    ctl.set_pref("mental_helper", "1")
    ctl.write_journal(BOOKED)
    helper.found = {"observations": observe(seen(BOOKED, "Study"))}
    ctl.end_session()
    sid = ctl.current.id
    run_processing(ctl, sid, more={"compare", "overviews"})
    sent = " ".join(c["prompt"] for c in helper.calls)
    assert helper.asked("overviews") and "heavy" not in sent and "safety note" not in sent
    ctl.export(str(tmp_path / "out.md"), "md")
    ctl.export(str(tmp_path / "out.json"), "json")
    for name in ("out.md", "out.json"):
        assert "heavy private" not in (tmp_path / name).read_text(encoding="utf-8")


def test_a_context_changed_on_another_device_during_the_jobs_is_kept(env):
    ctl, helper, _ = env
    study, gid = world(ctl)
    ctl.write_journal(BOOKED)
    helper.found = {"summary": summary(goals=[{"goal": "G1", "note": "Booked.", "met": []}]),
                    "observations": observe(seen(BOOKED, "Study"))}
    helper.block = threading.Event()
    ctl.end_session()
    sid = ctl.current.id
    ctl.approve_processing(sid, {"summary", "observations"}, compare=False)
    ctl.update_context(study, body="Third year.")                                    # e.g. from the phone
    ctl.delete_goal(gid)
    helper.block.set()
    settle(ctl)
    assert ctl.context(study)["body"] == "Third year." and texts(ctl, study) == [BOOKED]
    assert ctl.last_commit(sid)["record"]["notes"] == []


def test_a_restored_backup_keeps_the_evidence_and_can_still_be_undone(env, tmp_path):
    ctl, helper, _ = env
    study, _ = world(ctl)
    ctl.write_journal(BOOKED)
    helper.found = {"observations": observe(seen(BOOKED, "Study"))}
    sid = end_session(ctl)
    ctl.backup(str(tmp_path / "backup.db"))
    ctl.delete_session(sid)
    assert texts(ctl, study) == []
    staged, problems = ctl.stage_restore(str(tmp_path / "backup.db"))
    assert problems == []
    ctl.apply_restore(staged)
    assert texts(ctl, study) == [BOOKED]
    ctl.undo_commit(sid)
    assert texts(ctl, study) == []


# ---------------------------------------------------------------- no section selected

def private_world(ctl):
    """Two sections with a note and a goal each, none of them selected in the session."""
    ids = {}
    for name, goal in (("Allotment", "Plant the beans"), ("Lawsuit", "Answer the lawyer")):
        ids[name] = ctl.create_context(name, f"About the {name.lower()}.")
        ctl.add_goal(goal, [ids[name]], milestones=[{"title": f"First step of {name}"}])
        ctl.add_observation([ids[name]], f"A private note on the {name.lower()}.", "2025-01")
    return ids


PRIVATE = ("Allotment", "Lawsuit", "allotment", "lawsuit", "Plant the beans", "Answer the lawyer", "First step")


def test_without_a_selected_section_the_helper_learns_nothing_about_any(env):
    ctl, helper, _ = env
    private_world(ctl)
    ctl.write_journal("I watched the rain for an hour.")
    ctl.end_session()
    settle(ctl)
    sid = ctl.current.id
    p = ctl.processing_for(sid)
    assert [j.purpose for j in p.jobs] == ["summary"] and p.frozen.contexts == [] and p.frozen.goals == []
    helper.found = {"summary": summary("You watched the rain.")}
    ctl.approve_processing(sid, {"summary", "observations", "feelings"})        # asking for more doesn't widen it
    settle(ctl)
    assert len(helper.calls) == 1 and json.loads(helper.calls[0]["prompt"])["goals"] == []
    assert not any(x in helper.calls[0]["prompt"] + helper.calls[0]["system"] for x in PRIVATE)
    done = ctl.last_commit(sid)
    assert done["summary"] == "You watched the rain." and done["record"]["observations"] == []


def test_the_user_can_choose_sections_on_the_review(env):
    ctl, helper, _ = env
    ids = private_world(ctl)
    ctl.write_journal("The beans came up today.")
    ctl.end_session()
    settle(ctl)
    sid = ctl.current.id
    ctl.choose_sections(sid, [ids["Allotment"]])
    settle(ctl)
    jobs = ctl.processing_for(sid).jobs
    sent = "".join(j.text for j in jobs)
    assert [j.purpose for j in jobs] == ["summary", "observations"] and helper.calls == []          # still to be reviewed
    assert "Allotment" in sent and "Plant the beans" in sent and "Lawsuit" not in sent and "Answer the lawyer" not in sent
    assert "private note" not in sent and json.loads(ctl.session(sid)["context_ids"]) == []         # only for this ending
    run_processing(ctl, sid)
    with pytest.raises(ValueError):
        ctl.choose_sections(sid, [ids["Lawsuit"]])


def test_a_selection_whose_sections_are_gone_is_an_empty_one(env):
    ctl, _, _ = env
    ids = private_world(ctl)
    gone = ctl.create_context("Gone", "")
    ctl.select_context(gone)
    ctl.write_journal("One line.")
    ctl.store.execute("DELETE FROM contexts WHERE id = ?", (gone,))
    ctl.store.commit()
    ctl.end_session()
    settle(ctl)
    p = ctl.processing_for(ctl.current.id)
    assert ids and p.frozen.contexts == [] and not any(x in j.text for j in p.jobs for x in PRIVATE)


def test_mental_state_keeps_its_own_permission_without_sections(env):
    ctl, helper, _ = env
    private_world(ctl)
    ctl.set_pref("mental_record", "1")
    ctl.set_pref("mental_helper", "1")
    ctl.write_journal("By noon I felt irritable and this morning I felt calm.")
    helper.found = {"feelings": lambda r: {"reports": [
        {"source": r["messages"][0]["id"], "quote": q, "feelings": [f], "about": "me", "time": "now", "date": "", "certain": True}
        for q, f in (("By noon I felt irritable", "irritable"), ("this morning I felt calm", "calm"))]}}
    ctl.end_session()
    settle(ctl)
    sid = ctl.current.id
    assert [j.purpose for j in ctl.processing_for(sid).jobs] == ["summary", "feelings"]
    run_processing(ctl, sid)
    told = {e["emotions"][0][0]: (e["time_text"], e["precision"]) for _, d in ctl.mental_timeline(
        *(2 * [ctl.last_commit(sid)["created_utc"][:10]])) for e in d if e["source"] == "conversation"}
    assert set(told) <= {"Irritable", "Calm"} and told.get("Calm", ("this morning", "day")) == ("this morning", "day")
    ctl.undo_commit(sid)                                                         # takes them back, and a second round adds them once
    assert [k for k, *_ in feelings_of(ctl) if k == "conversation"] == []
