"""What the user corrects, takes back or says has changed: the wording, the note it means, End session, the next conversation, Undo.
Temporary storage, a fake provider for each role, synthetic text only."""
import json

import pytest

from app import clock, corrections, db, personal_repo, session_commit
from app.controller import Controller
from app.domain import Feeling
from fakes import FakeProvider, Helper, adapters, end_session, observe, seen, settle, use_agents

pytestmark = pytest.mark.integration


# ---------------------------------------------------------------- the user's words

@pytest.mark.parametrize("text, kind, explicit, wrong, right", [
    ("Correction for the record: Viktor told me about it in August, not in September.", "correct", True, {"sep"}, ("sep", "August")),
    ("I got the month wrong. I actually started in August.", "correct", True, set(), ()),
    ("I said the flat costs 900, but it is actually 950.", "correct", True, {"900"}, ("900", "950")),
    ("I paid 60 euros, not 40.", "correct", False, {"40"}, ("40", "60")),
    ("It wasn't Maria, it was Marta who called.", "correct", False, {"maria"}, ("maria", "Marta")),
    ("The shop is in Turin, not in Milan.", "correct", False, {"milan"}, ("milan", "Turin")),
    ("Lena is my cousin, not my sister.", "correct", False, {"sister"}, ()),
    ("I take back what I said about the choir.", "retract", True, set(), ()),
    ("Forget what I told you about the loan. It never happened.", "retract", True, set(), ())])
def test_the_words_of_a_correction(text, kind, explicit, wrong, right):
    m = corrections.read(text)
    assert (m.kind, m.explicit, {v for _, v in m.wrong}, m.right) == (kind, explicit, wrong, right)


@pytest.mark.parametrize("text", [
    "I enjoyed working with this team.", "I did not sleep well.", "I got the exam question wrong.", "I had a day off.",
    "My teacher gave me a correction.", "I got a new name tag.", "Should I correct what I said about May, not April?",
    "It was not only cold but also dark."])
def test_other_words_are_no_correction(text):
    assert corrections.read(text) is None


@pytest.mark.parametrize("text, different", [
    ("Ravi gave me the tent back.", True), ("I sold the van.", True), ("The loan is repaid.", True), ("I no longer sing there.", True),
    ("My coach gave me a pat on the back.", False), ("I carried the crate on my back.", False), ("Ravi likes the tent.", False)])
def test_words_that_say_something_is_different_now(text, different):
    assert corrections.changed(text) is different


@pytest.mark.parametrize("text, back", [
    ("Please take back the note about the auction.", True), ("Take that entry about the van back.", True), ("I withdraw my note about the auction.", True),
    ("I took the van back to the garage.", False), ("Take a note about the auction.", False), ("I withdrew money for the auction.", False)])
def test_words_that_take_a_note_back(text, back):
    mend = corrections.read(text, 0, len(text))
    assert (mend is not None and mend.kind == corrections.RETRACT) is back


def test_a_correction_does_not_spread_to_the_next_sentence():
    text = "Correction: Ida called in May, not in April. My brother visited me."
    assert corrections.read(text, text.index("My brother"), len(text)) is None


# ---------------------------------------------------------------- through End session

@pytest.fixture
def env(tmp_path):
    main, helper = FakeProvider(), Helper()
    ctl = Controller(str(tmp_path), listener=lambda e: None, adapters=adapters(main, helper))
    use_agents(ctl)
    ctl.set_settings(feeling=Feeling.READY)
    yield ctl, helper, main
    ctl.shutdown()


def decide(action, containing=""):
    """The agent's decision about every new note: the earlier note that has these words, else the first one."""
    def answer(request):
        to = next((e["id"] for e in request["earlier"] if containing in e["text"]), "E1")
        return {"decisions": [{"new_id": n["id"], "action": action, "earlier_id": to} for n in request["new"]]}
    return answer


def tell(ctl, helper, message, *notes, action="correct", about="", more=("compare",)):
    """One session in which the user writes `message`; `notes` are what the sub-agent makes of it."""
    ctl.write_journal(message)
    helper.found = {"observations": observe(*notes), "compare": decide(action, about)}
    sid = end_session(ctl, more=more)
    record = ctl.last_commit(sid)["record"]
    fresh(ctl)
    return sid, record


def fresh(ctl, **kw):
    """A new session about the same sections."""
    sections = [c["id"] for c in ctl.selected_contexts()]
    ctl.new_session(**kw)
    ctl.set_settings(feeling=Feeling.READY)
    for cid in sections:
        ctl.select_context(cid)


def active(ctl, cid):
    return [(e.text, e.date) for e in ctl.section_history(cid) if e.source != "context" and e.status == "confirmed"]


def section(ctl, name="Team"):
    cid = ctl.create_context(name, "")
    ctl.select_context(cid)
    return cid


def prompt(ctl, main, text):
    ctl.set_route("remote")
    ctl.prepare_remote(text)
    settle(ctl)
    if ctl.helper_prepared:
        ctl.approve_helper("once")
        settle(ctl)
    if ctl.prepared:
        ctl.approve_remote()
        settle(ctl)
    return main.calls[-1]["prompt"]


VIKTOR = "Correction for the record: Viktor told me about the interrupting in August, not in September."


def viktor(**kw):
    return seen("Viktor told me about the interrupting in August, not in September.", "Team",
                "Viktor told me in August that I interrupt people.", time="past", date="2026-08", **kw)


@pytest.mark.parametrize("action", ["correct", "refine"])       # "refine": what the agent really answered in report 8
def test_a_corrected_date_replaces_the_wrong_one(env, action):
    ctl, helper, main = env
    team = section(ctl)
    oid = ctl.add_observation([team], "Viktor told me that I interrupt people.", "2026-09")
    reading = seen("Viktor told me about the interrupting in August, not in September.", "Team",
                   "I interrupt people, which Viktor pointed out to me.", time="unclear", origin="interpretation")
    _, record = tell(ctl, helper, VIKTOR, viktor(), reading, action=action)
    assert active(ctl, team) == [("Viktor told me in August that I interrupt people.", "2026-08")]
    assert record["observations"] == [] and [c["id"] for c in record["corrected"]] == [oid] and len(record["evidence"]) == 1   # both quote one sentence
    [old] = ctl.record_revisions(oid)
    assert old["reason"] == "correction" and old["old"]["event_date"] == "2026-09" and old["commit_id"]
    assert "August" not in json.dumps(record) and "Viktor" not in json.dumps(record)            # IDs only
    sent = prompt(ctl, main, "When did Viktor tell me that I interrupt people?")
    assert "[Aug 2026" in sent and "Sep" not in sent


def test_another_person_and_date(env):
    ctl, helper, _ = env
    team = section(ctl)
    ctl.add_observation([team], "Ida asked me to lead the workshop.", "2026-05-12")
    tell(ctl, helper, "I got the month wrong. Ida asked me to lead the workshop in June.",
         seen("Ida asked me to lead the workshop in June.", "Team", time="past", date="2026-06"))
    assert active(ctl, team) == [("Ida asked me to lead the workshop in June.", "2026-06")]


def test_a_corrected_amount_keeps_the_rest_and_the_day_it_happened(env):
    ctl, helper, _ = env
    money = section(ctl, "Money")
    ctl.add_observation([money], "I lent Jonas 40 euros for the train to his sister's wedding.", "2026-03-02")
    _, record = tell(ctl, helper, "Correction: I lent Jonas 60 euros, not 40.", seen("I lent Jonas 60 euros, not 40.", "Money", "I lent Jonas 60 euros."))
    assert active(ctl, money) == [("I lent Jonas 60 euros for the train to his sister's wedding.", "2026-03-02")]
    assert len(record["corrected"]) == 1


def test_a_corrected_name_and_the_theme_that_repeats_it(env):
    ctl, helper, _ = env
    team = section(ctl)
    oid = ctl.add_observation([team], "Maria called about the workshop.", "2026-05-02")
    item = personal_repo.add_item(ctl.store, "relationship", "Maria and the workshop", [team])
    with ctl.store:
        personal_repo.assign_item(ctl.store, oid, item)
    sid, _ = tell(ctl, helper, "It wasn't Maria, it was Marta who called about the workshop.",
                  seen("It wasn't Maria, it was Marta who called about the workshop.", "Team", "Marta called about the workshop."))
    assert active(ctl, team) == [("Marta called about the workshop.", "2026-05-02")]
    assert [i["title"] for i in ctl.section_items(team)] == ["Marta and the workshop"]
    ctl.undo_commit(sid)
    assert active(ctl, team) == [("Maria called about the workshop.", "2026-05-02")]
    assert [i["title"] for i in ctl.section_items(team)] == ["Maria and the workshop"]


def test_what_is_taken_back_is_no_longer_used(env):
    ctl, helper, main = env
    team = section(ctl)
    ctl.add_observation([team], "Jonas wants to leave the choir.", "2026-05-02")
    ctl.add_observation([team], "Jonas plays the piano.", "2026-05-03")
    assert "leave the choir" in prompt(ctl, main, "What does Jonas want with the choir?")
    ctl.write_journal("I take back what I said about Jonas wanting to leave the choir.")
    helper.found = {"observations": observe(seen("I take back what I said about Jonas wanting to leave the choir.", "Team",
                                                 "I take back that Jonas wants to leave the choir.")), "compare": decide("retract", "choir")}
    sid = end_session(ctl, more=("compare",))
    assert active(ctl, team) == [("Jonas plays the piano.", "2026-05-03")]
    ctl.continue_session(sid)                                    # the same conversation learns that it doesn't hold
    sent = prompt(ctl, main, "And what do you know about Jonas now?")
    assert "[withdrawn · #" in sent and "Jonas wants to leave" not in sent.split("<<DATA")[1]
    assert "[withdrawn" not in prompt(ctl, main, "What else about Jonas?")        # said once


def test_two_events_with_the_same_person_stay_apart(env):
    ctl, helper, _ = env
    team = section(ctl)
    ctl.add_observation([team], "Viktor told me that I interrupt people.", "2026-09")
    ctl.add_observation([team], "Viktor told me that the budget is approved.", "2026-09")
    tell(ctl, helper, VIKTOR, viktor(), about="interrupt")
    assert active(ctl, team) == [("Viktor told me in August that I interrupt people.", "2026-08"),
                                 ("Viktor told me that the budget is approved.", "2026-09")]


def test_when_two_notes_could_be_meant_nothing_is_changed(env):
    ctl, helper, _ = env
    team = section(ctl)
    ctl.add_observation([team], "Viktor visited our office.", "2026-09-04")
    ctl.add_observation([team], "Viktor visited our warehouse.", "2026-09-20")
    _, record = tell(ctl, helper, "Correction: Viktor visited us in August, not in September.",
                     seen("Viktor visited us in August, not in September.", "Team", "Viktor visited us in August.", time="past", date="2026-08"))
    assert record["corrected"] == [] and len(active(ctl, team)) == 3
    assert record["checks"]["compare"]["unresolved_references"] == {"unclear_correction": 1}


def test_a_wrong_target_named_by_the_agent_is_not_followed(env):
    ctl, helper, _ = env
    team = section(ctl)
    ctl.add_observation([team], "Viktor told me that I interrupt people.", "2026-09")
    ctl.add_observation([team], "Viktor told me people like the new office.", "2026-07")
    _, record = tell(ctl, helper, VIKTOR, viktor(), about="office")
    assert record["corrected"] == [] and len(active(ctl, team)) == 3


@pytest.mark.parametrize("action", ["correct", "supersede", "contradict"])
def test_an_apparent_contradiction_stays_open(env, action):
    ctl, helper, _ = env
    team = section(ctl)
    ctl.add_observation([team], "I usually dislike working in groups.", "2026-02-01")
    _, record = tell(ctl, helper, "I enjoyed working with this team, unlike other groups.",
                     seen("I enjoyed working with this team, unlike other groups.", "Team"), action=action)
    assert record["corrected"] == [] and record["replaced"] == [] and len(active(ctl, team)) == 2
    assert [e.stance for e in ctl.section_history(team) if not e.over][-1] == "contradict"


@pytest.mark.parametrize("before, message, now, dated", [      # since when it is so, only the second one says
    ("I work at Alder Print.", "I left Alder Print and started working at Birch Books.", "I left Alder Print and work at Birch Books now.", False),
    ("I prefer coffee in the morning.", "I no longer drink coffee, I prefer tea in the morning now.", "I prefer tea in the morning now.", True)])
def test_what_has_changed_keeps_both(env, before, message, now, dated):
    ctl, helper, main = env
    work = section(ctl, "Work")
    ctl.add_observation([work], before, "2026-01-10")
    sid, record = tell(ctl, helper, message, seen(message, "Work", now), action="supersede")
    old, new = [e for e in ctl.section_history(work) if e.source != "context"]
    assert old.text == before and old.successor == new.id and old.over == new.order == clock.today().isoformat() and record["corrected"] == []
    assert bool(new.date) is dated and old.over_told is not dated
    sent = prompt(ctl, main, f"What do you know: {before}")
    assert f"no longer so{' since' if dated else ', as told on'} {personal_repo.date_label(new.order)}" in sent and now in sent
    ctl.undo_commit(sid)
    [old] = [e for e in ctl.section_history(work) if e.source != "context"]
    assert (old.text, old.over, old.successor) == (before, "", "")


def test_a_fresh_session_and_a_running_one_get_the_corrected_note(env):
    ctl, helper, main = env
    team = section(ctl)
    ctl.add_observation([team], "Viktor told me that I interrupt people.", "2026-09")
    assert "[Sep 2026" in prompt(ctl, main, "What did Viktor tell me about interrupting people?")
    ctl.write_journal(VIKTOR)
    helper.found = {"observations": observe(viktor()), "compare": decide("correct")}
    sid = end_session(ctl, more=("compare",))
    ctl.continue_session(sid)
    assert "[Aug 2026, corrected · #" in prompt(ctl, main, "So what did Viktor tell me about interrupting people?")
    fresh(ctl)
    sent = prompt(ctl, main, "What did Viktor tell me about interrupting people?")
    assert "[Aug 2026 · #" in sent and "Sep 2026" not in sent


def test_a_correction_never_reaches_a_section_that_was_not_chosen(env):
    ctl, helper, main = env
    team, family = section(ctl), ctl.create_context("Family", "")
    ctl.add_observation([family], "Viktor told me that I interrupt people.", "2026-09")
    _, record = tell(ctl, helper, VIKTOR, viktor())
    assert record["corrected"] == [] and active(ctl, family) == [("Viktor told me that I interrupt people.", "2026-09")]
    assert not any("Viktor told me that I interrupt" in c["prompt"] for c in helper.calls)
    assert len(active(ctl, team)) == 1


def test_undo_restores_the_note_and_the_next_answer(env):
    ctl, helper, main = env
    team = section(ctl)
    oid = ctl.add_observation([team], "Viktor told me that I interrupt people.", "2026-09")
    sid, _ = tell(ctl, helper, VIKTOR, viktor())
    out = ctl.undo_commit(sid)
    assert out["restored"] == ["Team"] and out["kept"] == []
    assert active(ctl, team) == [("Viktor told me that I interrupt people.", "2026-09")] and ctl.record_revisions(oid) == []
    assert "[Sep 2026" in prompt(ctl, main, "What did Viktor tell me about interrupting people?")


def test_undo_leaves_what_the_user_changed_since(env):
    ctl, helper, _ = env
    team = section(ctl)
    oid = ctl.add_observation([team], "Viktor told me that I interrupt people.", "2026-09")
    sid, _ = tell(ctl, helper, VIKTOR, viktor())
    ctl.correct_observation(oid, "Viktor told me in July that I interrupt people.", "2026-07")
    assert ctl.undo_commit(sid)["kept"] == ["Team"]
    assert active(ctl, team) == [("Viktor told me in July that I interrupt people.", "2026-07")]


def test_a_repeated_commit_changes_nothing(env):
    ctl, helper, _ = env
    team = section(ctl)
    oid = ctl.add_observation([team], "Viktor told me that I interrupt people.", "2026-09")
    drafts, write = [], session_commit.apply
    ctl._commit = lambda sid, revision, draft: drafts.append((sid, revision, draft)) or type(ctl)._commit(ctl, sid, revision, draft)
    tell(ctl, helper, VIKTOR, viktor())
    sid, revision, draft = drafts[0]
    write(ctl.store, ctl.store, sid, revision, draft)
    assert ctl.observation(oid)["version"] == 2 and len(ctl.record_revisions(oid)) == 1
    assert len(active(ctl, team)) == 1


def test_a_note_edited_meanwhile_is_not_overwritten(env):
    ctl, helper, _ = env
    team = section(ctl)
    oid = ctl.add_observation([team], "Viktor told me that I interrupt people.", "2026-09")
    def edit_first(request):
        db_ = db.connect(ctl.store.execute("PRAGMA database_list").fetchone()["file"])
        personal_repo.correct_observation(db_, oid, "Viktor told me kindly that I interrupt people.")
        db_.close()
        return decide("correct")(request)
    ctl.write_journal(VIKTOR)
    helper.found = {"observations": observe(viktor()), "compare": edit_first}
    sid = end_session(ctl, more=("compare",))
    record = ctl.last_commit(sid)["record"]
    assert ctl.observation(oid)["text"] == "Viktor told me kindly that I interrupt people."
    assert record["corrected"] == [] and record["checks"]["commit"]["unresolved_references"] == {"stale_reference": 1}
    assert len(active(ctl, team)) == 1                      # the correction is no fact of its own: it waits, unused, for the user
    [held] = record["held"]
    assert ctl.observation(held)["unfiled"] == 1 and ctl.observation(held)["context_ids"] == []


def test_a_corrected_note_can_be_corrected_again_even_back(env):
    ctl, helper, _ = env
    team = section(ctl)
    oid = ctl.add_observation([team], "Viktor told me that I interrupt people.", "2026-09")
    first, _ = tell(ctl, helper, VIKTOR, viktor())
    back = "I got that wrong: Viktor told me about the interrupting in September, not in August."
    second, _ = tell(ctl, helper, back, seen("Viktor told me about the interrupting in September, not in August.", "Team",
                                             "Viktor told me that I interrupt people.", time="past", date="2026-09"))
    assert active(ctl, team) == [("Viktor told me that I interrupt people.", "2026-09")]
    assert [r["reason"] for r in ctl.record_revisions(oid)] == ["correction", "correction"]
    ctl.undo_commit(second)
    assert active(ctl, team) == [("Viktor told me in August that I interrupt people.", "2026-08")]


def test_the_same_words_about_another_day_are_the_correction(env):
    ctl, helper, _ = env
    team = section(ctl)
    ctl.add_observation([team], "Viktor told me that I interrupt people.", "2026-09")
    tell(ctl, helper, VIKTOR, {**viktor(), "text": "Viktor told me that I interrupt people."})
    assert active(ctl, team) == [("Viktor told me that I interrupt people.", "2026-08")]


def test_a_correction_within_one_conversation_keeps_only_the_right_version(env):
    ctl, helper, _ = env
    team = section(ctl)
    ctl.write_journal("I lent Jonas 40 euros.")
    _, record = tell(ctl, helper, "Correction: I lent Jonas 60 euros, not 40.", seen("I lent Jonas 40 euros.", "Team"),
                     seen("I lent Jonas 60 euros, not 40.", "Team", "I lent Jonas 60 euros."), more=())
    assert [t for t, _ in active(ctl, team)] == ["I lent Jonas 60 euros."]
    assert record["checks"]["observations"]["rejection_reasons"] == {"corrected_later": 1}


def test_without_the_comparison_both_notes_stay(env):
    ctl, helper, _ = env
    team = section(ctl)
    ctl.add_observation([team], "Viktor told me that I interrupt people.", "2026-09")
    _, record = tell(ctl, helper, VIKTOR, viktor(), more=())
    assert record["corrected"] == [] and len(active(ctl, team)) == 2


def test_overview_theme_export_and_deletion_follow(env):
    ctl, helper, _ = env
    team = section(ctl)
    oid = ctl.add_observation([team], "Viktor told me that I interrupt people.", "2026-09")
    ctl.write_journal(VIKTOR)
    asked = []
    def overviews(request):
        asked.append(request)
        return {"overviews": [{"section": "S1", "text": "Viktor told me in August that I interrupt people.",
                               "sources": [request["sections"][0]["notes"][0]["id"]]}]}
    helper.found = {"observations": observe(viktor()), "compare": decide("correct"), "overviews": overviews}
    first = ctl.current.id
    end_session(ctl, more=("compare", "overviews"))
    assert [n["happened"] for n in asked[0]["sections"][0]["notes"]] == ["2026-08"]         # not the withdrawn version
    assert not ctl.section_overview(team)["stale"]
    exported = json.dumps(personal_repo.collect(ctl.store))
    assert "Viktor told me in August that I interrupt people." in exported
    ctl.delete_session(first or ctl.current.id, keep_derived=False)
    assert ctl.record_revisions(oid) == [] and active(ctl, team) == [("Viktor told me in August that I interrupt people.", "2026-08")]
    ctl.delete_observation(oid)
    assert ctl.store.execute("SELECT COUNT(*) FROM personal_revisions").fetchone()[0] == 0


def test_a_session_only_chat_corrects_nothing_before_it_is_saved(env):
    ctl, helper, _ = env
    team = section(ctl)
    ctl.add_observation([team], "Viktor told me that I interrupt people.", "2026-09")
    fresh(ctl, persistence="session_only")
    ctl.write_journal(VIKTOR)
    helper.found = {"observations": observe(viktor()), "compare": decide("correct")}
    sid = end_session(ctl, more=("compare",))
    assert active(ctl, team) == [("Viktor told me that I interrupt people.", "2026-09")]
    ctl.save_pending_commit(sid)
    settle(ctl)
    assert active(ctl, team) == [("Viktor told me in August that I interrupt people.", "2026-08")]
