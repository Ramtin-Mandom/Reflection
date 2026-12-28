"""End session through the controller: review, the jobs, partial failure, the second round, recovery and Mental State.
Temporary on-disk storage, a fake provider for each role, synthetic text only."""
import json
import threading
import time

import pytest

from app import db, providers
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
    assert [c["prompt"] for c in helper.calls] == [j.text for j in p.jobs]       # exactly what was reviewed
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
        return {"decisions": [{"note": n["id"], "action": action, "with": request["earlier"][0]["id"]}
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
    ("Years ago I wanted to kill myself.", None),                       # no date to put it on, so it isn't recorded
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
