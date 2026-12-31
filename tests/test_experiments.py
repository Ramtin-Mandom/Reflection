"""Life experiments through the controller: the notebook, the end and its summary, chains and discoveries. Temporary storage, a fake sub-agent, synthetic text."""
import threading
import time

import pytest

from app import experiment_repo as repo
from app import experiment_summary as summaries
from app import personal_repo, providers
from app.controller import Controller
from app.personal_repo import Conflict
from fakes import adapters, settle
from test_automatic import env, ids, make  # noqa: F401 - the fixture

pytestmark = pytest.mark.integration

PLAN = {"format": "repeated", "question": "Does motivation change after I start?", "activity": "Open a familiar task for up to five minutes", "prediction": "I'll get bored and stop.", "target": 5}
MEASURES = [{"key": "will", "label": "Willingness", "type": "scale", "points": ["before", "after"]}, {"key": "went", "label": "Continued", "type": "yesno"}]
MONDAY = {"status": "tried", "date": "2026-05-04", "values": {("will", "before"): 2, ("will", "after"): 7, ("went", "after"): "yes"}, "outcome": "Fixed one bug and kept working for 40 minutes."}
WEDNESDAY = {"status": "tried", "date": "2026-05-06", "values": {("will", "before"): 3, ("will", "after"): 5, ("went", "after"): "no"}, "outcome": "Left for class.", "entry": "dictated"}
FRIDAY = {"status": "tried", "date": "2026-05-08", "values": {("will", "before"): 1, ("will", "after"): None, ("went", "after"): None}, "outcome": "Opened the editor and forgot the second rating."}


def until(what, seconds=5):
    end = time.time() + seconds
    while not what():
        assert time.time() < end
        time.sleep(0.01)


def start(ctl, plan=PLAN, measures=MEASURES, **kw):
    eid = ctl.create_experiment(plan, measures, **kw)
    ctl.accept_experiment(eid, 1)
    return eid


def three(ctl, **kw):
    eid = start(ctl, **kw)
    return eid, [ctl.record_attempt(eid, d) for d in (MONDAY, WEDNESDAY, FRIDAY)]


def finished(ctl, text="Starting helped when I already knew what to do.", **kw):
    eid, attempts = three(ctl, **kw)
    ctl.begin_reflection(eid)
    ctl.answer_reflection(eid, text)
    ctl.finish_experiment(eid)
    return eid, attempts


def answer(**kw):
    return {"account": {"text": "3 attempts were recorded. Willingness rose on both days rated twice, by 5 and 2 points.", "sources": ["C", "A1", "A2"]},
            "reactions": [{"text": "“Starting helped when I already knew what to do.”", "view": "user", "sources": ["R2"]}], "prediction": {"text": "", "sources": []},
            "limits": [{"text": "The second rating of one occasion is missing.", "sources": ["A3"]}], "open_question": "Would choosing the task the night before help?", **kw}


@pytest.fixture
def summary_env(env):  # noqa: F811
    ctl, main, helper, events = env
    said = {"with": answer()}
    before = helper.answer
    helper.answer = lambda prompt, schema: said["with"] if schema is summaries.SCHEMA else before(prompt, schema)
    return ctl, helper, said


# ---------------------------------------------------------------- the notebook

def test_accepted_twice_and_restarted_is_one_plan_with_no_attempt(tmp_path):
    ctl = Controller(str(tmp_path), adapters=adapters(None, None))
    eid = ctl.create_experiment(PLAN, MEASURES)
    assert ctl.accept_experiment(eid, 1, "k") == ctl.accept_experiment(eid, 1, "k") == eid
    ctl.shutdown()
    ctl = Controller(str(tmp_path), adapters=adapters(None, None))
    [row] = ctl.experiments()
    assert (row["state"], row["progress_text"], row["started_utc"]) == ("active", "0 of 5 attempts recorded", None)
    ctl.shutdown()


def test_three_occasions_say_what_the_blueprint_says(env):  # noqa: F811
    ctl = env[0]
    eid, (monday, *_) = three(ctl)
    for text in ("one", "two", "three"):
        ctl.add_experiment_note(eid, text, monday)
    x = ctl.experiment(eid)
    assert x["progress_text"] == "3 of 5 attempts recorded" and x["started_utc"] == "2026-05-04"
    text = " ".join(x["findings"])
    assert "Willingness rose on both occasions rated twice, by 5 and 2." in text and "+3.5 across those 2 pairs" in text and "yes on 1 of 2 occasions" in text
    ctl.finish_experiment(eid)
    assert [a["outcome"] for a in ctl.experiment(eid)["attempts"]] == [d["outcome"] for d in (MONDAY, WEDNESDAY, FRIDAY)]
    with pytest.raises(ValueError):
        ctl.record_attempt(eid, MONDAY)
    other = start(ctl)
    assert ctl.begin_reflection(other)[1] == "What would you like to remember about why this didn't happen?"
    assert ctl.finish_experiment(other)["reflection"] == "skipped" and not ctl.experiment(other)["findings"]


def test_a_broken_entry_writes_nothing_and_an_old_plan_keeps_its_scale(env):  # noqa: F811
    ctl = env[0]
    eid = start(ctl)
    for bad in ({("will", "before"): 2, ("will", "after"): 70}, {("other", "after"): 1}):
        with pytest.raises((ValueError, Conflict)):
            ctl.record_attempt(eid, {**MONDAY, "note": "kept?", "values": bad})
    assert not ctl.experiment(eid)["attempts"] and not ctl.store.execute("SELECT 1 FROM experiment_notes").fetchone()
    ctl.record_attempt(eid, MONDAY)
    v = ctl.experiment(eid)["version"]
    ctl.revise_experiment(eid, v, PLAN, [{**MEASURES[0], "high": 5}], "simpler")
    ctl.record_attempt(eid, {"status": "tried", "values": {("will", "before"): 1, ("will", "after"): 2}})
    ctl.record_attempt(eid, {**WEDNESDAY, "values": {("will", "before"): 3, ("will", "after"): 5}}, plan_rev=1)
    x = ctl.experiment(eid)
    assert sorted(a["plan_rev"] for a in x["attempts"]) == [1, 1, 2] and "+3.5 across those 2 pairs" in " ".join(x["findings"])
    with pytest.raises(Conflict):
        ctl.revise_experiment(eid, v, PLAN, [])


def test_the_same_occasion_is_asked_about_and_counts_once(env):  # noqa: F811
    ctl = env[0]
    eid, (monday, *_) = three(ctl)
    again = ctl.record_attempt(eid, {"status": "tried", "date": "2026-05-04", "outcome": "Worked on that bug.", "maybe": monday})
    assert ctl.experiment(eid)["progress_text"] == "3 of 5 attempts recorded · 1 may be told twice"
    ctl.join_attempts(monday, again)
    x = ctl.experiment(eid)
    assert x["progress"]["recorded"] == 3 and [n["text"] for n in x["attempts"][0]["notes"]] == ["Worked on that bug."]
    third = ctl.record_attempt(eid, {"status": "tried", "maybe": monday})
    ctl.keep_attempts_apart(third)
    assert ctl.experiment(eid)["progress"]["recorded"] == 4


def test_temporary_work_stays_in_memory_until_it_is_kept(env, tmp_path):  # noqa: F811
    ctl = env[0]
    ctl.set_persistence("session_only")
    tid = ctl.write_journal("I opened the editor and it was fine.")
    eid = start(ctl, temporary=True)
    aid = ctl.attach_to_experiment(eid, ctl.current.id, tid, "I opened the editor and it was fine.", "attempt")
    assert ctl.attach_to_experiment(eid, ctl.current.id, tid, "I opened the editor and it was fine.", "attempt") == aid
    assert ctl.has_unsaved_session_only() and not ctl.store.execute("SELECT 1 FROM experiments").fetchone()
    ctl.keep_experiment(eid)
    x = ctl.experiment(eid)
    assert not x["temporary"] and len(x["attempts"]) == 1 and not x["attempts"][0]["sources"]
    assert not any(ctl.current.id in str(tuple(r)) or tid in str(tuple(r)) for t in ("experiment_sources", "experiment_attempts", "experiment_offers") for r in ctl.store.execute(f"SELECT * FROM {t}"))


# ---------------------------------------------------------------- the end and the summary

def test_a_removed_entry_leaves_no_trace_in_the_request(summary_env):
    ctl, helper, _ = summary_env
    eid, (monday, *_) = finished(ctl)
    p = ctl.prepare_experiment_summary(eid)
    assert "+3.5" in p.request.text and "40 minutes" in p.request.text and p.request.coverage["attempts"] == 3
    p = ctl.without_experiment_entry(f"attempt:{monday}")
    assert "+3.5" not in p.request.text and "40 minutes" not in p.request.text and "3 of 5" not in p.request.text and "2 of 5 attempts" in p.request.text
    ctl.decline_experiment_summary()
    assert not [c for c in helper.calls if c["schema"] is summaries.SCHEMA] and ctl.experiment(eid)["state"] == "finished"
    ctl.write_experiment_summary(eid, "It helped to start small.")
    assert ctl.experiment(eid)["saved"]["text"] == "It helped to start small."


def test_a_draft_is_reviewed_saved_corrected_and_undone(summary_env):
    ctl, helper, _ = summary_env
    eid, _ = finished(ctl)
    ctl.prepare_experiment_summary(eid)
    sid = ctl.approve_experiment_summary()
    settle(ctl)
    [s] = ctl.experiment(eid)["summaries"]
    assert s["status"] == "draft" and "rose on both days" in s["text"] and s["result"]["reactions"][0]["sources"][0].startswith("turn:")
    ctl.save_experiment_summary(eid, sid, s["text"])
    ctl.save_experiment_summary(eid, sid, "Shorter.", ctl.experiment(eid)["saved"]["version"])
    assert ctl.experiment(eid)["saved"]["text"] == "Shorter."
    ctl.undo_experiment_summary(eid, sid)
    x = ctl.experiment(eid)
    assert x["saved"] is None and x["turns"] and x["state"] == "finished"


@pytest.mark.parametrize("change", ["edit", "reopen", "delete"])
def test_a_late_answer_is_not_used(summary_env, change):
    ctl, helper, _ = summary_env
    eid, (monday, *_) = finished(ctl)
    helper.block = threading.Event()
    ctl.prepare_experiment_summary(eid)
    sid = ctl.approve_experiment_summary()
    until(lambda: helper.calls)
    if change == "edit":
        ctl.edit_attempt(monday, 1, {**MONDAY, "values": {("will", "before"): 2, ("will", "after"): 4}})
    elif change == "reopen":
        ctl.reopen_experiment(eid)
    else:
        ctl.delete_experiment(eid)
    helper.block.set()
    settle(ctl)
    s = repo.summary(ctl.store, sid)
    assert s is None if change == "delete" else s["status"] in ("stale", "unknown", "cancelled") and not s["text"]
    if change == "reopen":
        x = ctl.experiment(eid)
        assert x["state"] == "active" and x["finishes"][0]["reopened_utc"] and [t["text"] for t in repo.turns_of(ctl.store, x["finishes"][0]["id"])][1].startswith("Starting helped")
    assert sum(c["schema"] is summaries.SCHEMA for c in helper.calls) == 1


def test_an_unknown_delivery_is_never_sent_again_by_itself(tmp_path):
    ctl, _, helper, _ = make(tmp_path)
    before = helper.answer
    helper.answer = lambda prompt, schema: providers.ProviderError("unknown") if schema is summaries.SCHEMA else before(prompt, schema)
    eid, _ = finished(ctl)
    ctl.prepare_experiment_summary(eid)
    sid = ctl.approve_experiment_summary()
    settle(ctl)
    assert repo.summary(ctl.store, sid)["status"] == "unknown"
    with ctl.store:
        repo.set_summary(ctl.store, sid, status="running")
    ctl.shutdown()
    ctl = make(tmp_path)[0]
    settle(ctl)
    assert repo.summary(ctl.store, sid)["status"] == "unknown" and not ctl.experiment_jobs and ctl.experiment(eid)["turns"]
    ctl.shutdown()


@pytest.mark.parametrize("bad", [{"account": {"text": "4 attempts were recorded.", "sources": ["C"]}}, {"account": {"text": "It went well.", "sources": ["A9"]}},
                                 {"account": {"text": "It went well.", "sources": []}}, {"account": {"text": "You said “I love mornings”.", "sources": ["R2"]}},
                                 {"account": {"text": "This caused your motivation.", "sources": ["C"]}}, {"next": "Try it again"}])
def test_an_answer_without_support_is_refused(summary_env, bad):
    ctl, _, said = summary_env
    eid, _ = finished(ctl)
    said["with"] = answer(**bad)
    ctl.prepare_experiment_summary(eid)
    ctl.approve_experiment_summary()
    settle(ctl)
    assert [s["status"] for s in ctl.experiment(eid)["summaries"]] == ["failed"]


@pytest.mark.parametrize("text,fine", [("The relief came from stopping or from the sorting. The entry doesn't separate the two.", True), ("The entry can't tell the two apart.", True), ("Either of these two possibilities fits.", True), ("The entry doesn't say which of the two mattered.", True), ("The two can't be told apart.", True), ("There are two possible readings.", True), ("Which of the two attempts helped is open.", False),
                                       ("You tried it two times.", False), ("The two attempts went well.", False), ("The two went well.", False), ("You sorted the two albums.", False), ("It took two minutes.", False), ("You stopped after 2.", False)])
def test_a_phrase_that_points_back_is_no_number(text, fine):
    """The first live run lost a sound summary over “the two”. A count that isn't in the request is still refused."""
    entry = summaries.Entry("attempt:x", "A1", "", "I stopped after five minutes. I felt relieved.", "1")
    request = summaries.Request((entry,), "1 attempt recorded.", "<<DATA Q>>\n1 attempt recorded.\n" + entry.text)
    data = answer(account={"text": text, "sources": ["A1"]}, reactions=[], limits=[], open_question="")
    if fine:
        assert summaries.check(data, request)["account"]["text"] == text
    else:
        with pytest.raises(summaries.Refused, match="number"):
            summaries.check(data, request)


@pytest.mark.parametrize("text,fine", [("The rushed feeling may have come from the rule. The entry doesn't say what caused it, so this is only a possibility.", True), ("One occasion can’t show whether starting caused the relief.", True),
                                       ("It is unclear what caused the relief.", True), ("One attempt doesn't prove anything.", True), ("This is not proof that starting helps.", True), ("There is no guarantee that it goes the same way again.", True),
                                       ("What caused the relief?", True), ("Whether stopping caused the relief stays open.", True), ("No cause can be proven here.", True), ("Whether you liked it or not, starting caused the relief.", False), ("This caused your motivation.", False), ("Not correcting caused the rush.", False), ("No rule caused more relief than this one.", False),
                                       ("The entry doesn't say much, but starting caused the relief.", False), ("The entry doesn't say much and starting caused the relief.", False), ("That is what caused the relief.", False),
                                       ("You felt better because of the experiment.", False), ("This proves that starting helps.", False), ("You don't need proof, starting guarantees relief.", False)])
def test_only_a_claimed_cause_is_refused(text, fine):
    """The second live run lost a sound summary because it said that the cause isn't known."""
    entry = summaries.Entry("attempt:x", "A1", "", "I felt relieved, and rushed.", "1")
    request = summaries.Request((entry,), "1 attempt recorded.", "<<DATA Q>>\n1 attempt recorded.\n" + entry.text)
    data = answer(account={"text": text, "sources": ["A1"]}, reactions=[], limits=[], open_question="")
    if fine:
        assert summaries.check(data, request)["account"]["text"] == text
    else:
        with pytest.raises(summaries.Refused, match="unsupported"):
            summaries.check(data, request)


@pytest.mark.parametrize(("text", "asserts_cause"), [
    ("The entry doesn't say how long the writing took, what was written, or what caused the rushed feeling.", False),
    ("The entry doesn't say how long it took, but the rule caused the rushed feeling.", True),
    ("The entry doesn't say how long it took, what was written, or what caused the rush. The rule caused it.", True),
    ("Was the feeling of being rushed caused by the task's unfamiliarity, by the time you had, or by something else?", False),
    ("You were rushed. It was caused by the task's unfamiliarity, or was it?", True),
])
def test_uncertainty_applies_to_indirect_questions_in_a_list(text, asserts_cause):
    assert summaries._names_a_cause(text) is asserts_cause


def test_unverified_count_in_an_optional_limit_leaves_the_supported_draft():
    entry = summaries.Entry("attempt:x", "A1", "", "I felt rushed.", "1")
    counts = "33 of 40 attempts recorded."
    request = summaries.Request((entry,), counts, "<<DATA Q>>\n" + counts + "\n" + entry.text)
    account = {"text": "You felt rushed.", "sources": ["A1"]}
    good_limit = {"text": "The record does not say what caused the rushed feeling.", "sources": ["A1"]}
    bad_count = {"text": "20 of the 40 intended attempts have no entry.", "sources": ["C"]}
    data = answer(account=account, reactions=[], limits=[good_limit, bad_count], open_question="")

    draft = summaries.check(data, request)
    assert draft["account"]["text"] == account["text"]
    assert [limit["text"] for limit in draft["limits"]] == [good_limit["text"]]
    with pytest.raises(summaries.Refused, match="number"):
        summaries.check({**data, "account": bad_count}, request)
    with pytest.raises(summaries.Refused, match="unknown_label"):
        summaries.check({**data, "limits": [{**bad_count, "sources": ["A9"]}]}, request)


def test_a_restore_stops_what_is_under_way(summary_env, tmp_path):
    ctl, helper, _ = summary_env
    eid, _ = finished(ctl)
    ctl.backup(str(tmp_path / "copy.db"))
    helper.block = threading.Event()
    ctl.prepare_experiment_summary(eid)
    ctl.approve_experiment_summary()
    ctl.apply_restore(ctl.stage_restore(str(tmp_path / "copy.db"))[0])
    helper.block.set()
    settle(ctl)
    assert ctl.experiment(eid)["summaries"] == [] and ctl.experiment(eid)["state"] == "finished"


# ---------------------------------------------------------------- chains

def chain_of_four(ctl):
    def plan(q, a):
        return {"question": q, "activity": a}
    one = start(ctl, plan("Why do my personal projects stall?", "Freeze scope for one week"), ())
    ctl.finish_experiment(one)
    two = ctl.branch_experiment(one, plan("Does showing it help?", "Share a rough version every Friday"), (), "factor")
    three_ = ctl.branch_experiment(two, plan("Is it accountability?", "Send a private progress check-in"), (), "explanation")
    four = ctl.branch_experiment(two, plan("Is it feedback?", "Ask for one specific piece of feedback"), (), "explanation")
    return one, two, three_, four


def test_a_branch_moves_whole_and_undo_waits_for_nothing_else(env):  # noqa: F811
    ctl = env[0]
    one, two, three_, four = chain_of_four(ctl)
    cid = ctl.experiment(one)["chain_id"]
    assert [x["id"] for x in ctl.experiment(four)["path"]] == [one, two]
    for bad in (four, two):
        with pytest.raises(ValueError):
            ctl.move_experiment(two, bad)
    mid = ctl.move_experiment(three_, four, ctl.branch_versions(three_))
    ctl.accept_experiment(three_, 1)
    ctl.record_attempt(three_, {"status": "tried", "outcome": "No comments."})
    ctl.undo_move(mid)
    x = ctl.experiment(three_)
    assert x["parent_id"] == two and x["attempts"][0]["outcome"] == "No comments."
    split = ctl.group_experiment(two, question="Does an audience help?")
    assert {e["id"] for e in ctl.chain(ctl.experiment(four)["chain_id"])["members"]} == {two, three_, four} and ctl.experiment(four)["chain_id"] != cid
    ctl.detach_experiment(four)
    with pytest.raises(Conflict):
        ctl.undo_move(split)
    ctl.undo_move(ctl.last_move()["id"])
    merged = ctl.merge_chains(cid, ctl.experiment(four)["chain_id"])
    assert len(ctl.chains()) == 1 and len(ctl.chain(cid)["members"]) == 4
    ctl.undo_move(merged)
    assert len(ctl.chains()) == 2 and ctl.experiment(four)["parent_id"] == two
    old = ctl.branch_versions(two)
    ctl.archive_experiment(two)
    assert all(ctl.experiment(i)["archived_utc"] for i in (two, three_, four))
    with pytest.raises(Conflict):
        ctl.archive_experiment(two, False, old)
    ctl.delete_experiment(two)
    assert ctl.experiment(three_)["parent_id"] is None and ctl.experiment(three_)["attempts"]


def test_what_the_user_makes_of_a_question_is_no_occasion(env):  # noqa: F811
    ctl = env[0]
    one, two, *_ = chain_of_four(ctl)
    cid = ctl.experiment(one)["chain_id"]
    ctl.set_chain(cid, 0, status="inconclusive", understanding="Feedback matters more than checking in.", support=[[one, "support"]])
    assert ctl.chain(cid)["current"] and not ctl.store.execute("SELECT 1 FROM personal_observations").fetchone()
    ctl.reopen_experiment(one)
    assert not ctl.chain(cid)["current"]


# ---------------------------------------------------------------- discoveries

def test_correcting_monday_takes_the_old_claim_back(env):  # noqa: F811
    ctl = env[0]
    career = ids(ctl)["Career"]
    eid, (monday, *_) = finished(ctl)
    sid = ctl.write_experiment_summary(eid, "Willingness rose by 3.5 on average across two pairs.")
    did = ctl.keep_discovery({"text": "Starting helps when I know the first step.", "scope": "personal coding projects"}, [(eid, "", "support")])
    item = ctl.save_discovery_to_history(did, 1, [career])
    ctl.use_in_chats("summary", sid, ctl.excerpt_text("summary", sid), [career])
    ctl.use_in_chats("discovery", did, ctl.excerpt_text("discovery", did), [career])
    ctl.edit_attempt(monday, 1, {**MONDAY, "values": {**MONDAY["values"], ("will", "after"): 4}})
    x = ctl.experiment(eid)
    assert "+2 across those 2 pairs" in " ".join(x["findings"]) and not x["saved_holds"] and len(x["attempts"]) == 3
    assert [tuple(r) for r in ctl.store.execute("SELECT status, text FROM experiment_uses")] == [("stale", "")] * 2
    assert not ctl.discoveries()[0]["current"] and personal_repo.item(ctl.store, item)["status"] == "disputed"


def test_one_occasion_is_one_note_and_its_correction_disputes_it(env):  # noqa: F811
    ctl = env[0]
    career = ids(ctl)["Career"]
    eid, (monday, *_) = three(ctl)
    proposed = ctl.proposed_observation(monday)
    assert proposed["text"].startswith("Fixed one bug") and not ctl.store.execute("SELECT 1 FROM personal_observations").fetchone()
    pid = ctl.add_pattern("Starting", "Starting changes how I feel", [career], [ctl.add_observation([career], "I started and it went well.", "2026-04-01")])
    oid = ctl.publish_attempt(monday, 1, proposed["text"], [career], pid)
    assert ctl.publish_attempt(monday, 1, proposed["text"], [career], pid) == oid
    assert ctl.pattern(pid)["counts"]["occurred"] == 2
    ctl.edit_attempt(monday, 1, {**MONDAY, "status": "skipped", "values": {}})
    assert personal_repo.observation(ctl.store, oid)["status"] == "disputed" and ctl.pattern(pid)["counts"]["occurred"] == 1


def test_deleting_an_entry_empties_the_requests_that_held_it(summary_env):
    ctl, _, _ = summary_env
    eid, (monday, *_) = finished(ctl)
    ctl.prepare_experiment_summary(eid)
    ctl.approve_experiment_summary()
    settle(ctl)
    ctl.delete_attempt(monday)
    s = ctl.experiment(eid)["summaries"][0]
    assert (s["status"], s["request_text"], s["text"]) == ("stale", "", "")


def test_the_export_has_the_notebook(env, tmp_path):  # noqa: F811
    ctl = env[0]
    finished(ctl)
    for fmt in ("json", "markdown"):
        ctl.export(str(tmp_path / fmt), fmt)
        assert "Fixed one bug" in (tmp_path / fmt).read_text(encoding="utf-8")
