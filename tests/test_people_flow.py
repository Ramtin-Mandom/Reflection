"""People and occasions from End session to the next conversation: the loan, the two Toms and what may be undone.
Temporary storage, a fake provider for each role, synthetic text only."""
import json
import threading
import time

import pytest

from app import entity_repo, session_commit
from app.controller import Controller
from app.domain import Feeling
from fakes import FakeProvider, Helper, adapters, end_session, observe, seen, settle, summary, use_agents

pytestmark = pytest.mark.integration
LOAN = "Tom the chemistry teacher lent me his projector until the holidays."
EVENING = "Tom, my partner, wants quiet evenings."
LENS = "The projector Tom lent me has a scratched lens."


def who(name, role="", **kw):
    return {"name": name, "kind": "person", "role": role, "words": "", "from": "", "until": "", **kw}


@pytest.fixture
def env(tmp_path):
    main, helper = FakeProvider(), Helper()
    ctl = Controller(str(tmp_path), adapters=adapters(main, helper))
    use_agents(ctl)
    ctl.set_up_tree()
    ctl.set_settings(feeling=Feeling.LOST)
    at = {n.name: n.id for n in ctl.tree().values()}
    at["Teaching"] = ctl.add_child_context(at["Career"], "Teaching", "The school and its people")
    yield ctl, helper, at
    ctl.shutdown()


def tell(ctl, helper, text, *items, pick=(), compare=None, **more):
    """One session: the user writes, ends it and allows everything. Returns its commit's record."""
    if ctl.session() and ctl.session()["state"] == "reviewed":
        ctl.new_session()
        ctl.set_settings(feeling=Feeling.LOST)
    for cid in pick:
        ctl.select_context(cid)
    ctl.write_journal(text)
    helper.found = {"observations": observe(*items), **({"compare": compare} if compare else {}), **more}
    sid = end_session(ctl, more=("compare", "overviews"))
    return sid, ctl.last_commit(sid)["record"]


def by_text(ctl, cid, text):
    return next(e for e in ctl.section_history(cid) if e.text == text)


def test_the_loan_is_retold_the_toms_are_told_apart_and_a_mistake_is_undone(env):
    ctl, helper, at = env
    _, rec = tell(ctl, helper, LOAN, seen(LOAN, "Teaching", who=[who("Tom", "chemistry teacher"), who("me", "borrower"), who("Anna", "")]), pick=[at["Teaching"]])
    assert rec["mentions"] == 1                                       # Anna isn't in the note
    tell(ctl, helper, EVENING, seen(EVENING, "Relationships", who=[who("Tom", "partner")]), pick=[at["Relationships"]])
    [group] = ctl.waiting()["people"]
    assert len(group["mentions"]) == 2 and ctl.people() == []         # the same name is only a question
    first = ctl.same_person([m["id"] for m in group["mentions"]])     # the user's own mistake
    [tom] = ctl.people()
    wrong = [m["id"] for m in tom["mentions"] if m["text"] == EVENING]
    split = ctl.split_person(tom["person"].id, wrong)
    assert sorted(p["person"].known_as for p in ctl.people()) == ["chemistry teacher", "partner"]
    ctl.undo_decision(split)
    assert len(ctl.people()) == 1
    ctl.split_person(tom["person"].id, wrong)

    # Retold in another session: the sub-agent sees the people it may be with a note that tells them apart, and the occasion counts once.
    def compare(r):
        loan = next(e["id"] for e in r["earlier"] if e["text"] == LOAN)
        teacher = next(p["id"] for p in r["people"] if "chemistry teacher" in p["roles"])
        return {"decisions": [{"new_id": "N1", "action": "create", "earlier_id": "", "occasion": loan}],
                "people": [{"mention": "W1", "is": teacher, "because": loan}]}
    _, rec = tell(ctl, helper, LENS, seen(LENS, "Teaching", who=[who("Tom", "lent the projector")]), pick=[at["Teaching"]], compare=compare)
    asked = helper.asked("compare")[-1]
    assert EVENING not in json.dumps(asked) and len(asked["people"]) == 1       # the other Tom's section isn't part of this review
    assert rec["occasions"] == 1 and rec["mentions"] == 1
    [group], [match] = ctl.waiting()["people"], ctl.waiting()["occasions"]
    assert group["mentions"][0]["status"] == "suggested" and match["note"]["text"] == LENS and match["others"][0]["text"] == LOAN
    ctl.same_person([group["mentions"][0]["id"]], group["mentions"][0]["suggested_id"])
    ctl.same_occasion(match["note"]["id"], True)
    assert by_text(ctl, at["Teaching"], LENS).event == by_text(ctl, at["Teaching"], LOAN).event != ""
    assert ctl.waiting() == {"people": [], "occasions": [], "unfiled": []}
    ctl.undo_decision(first)                                          # settled again since: stays


def test_a_guess_without_a_note_about_that_person_is_no_suggestion(env):
    ctl, helper, at = env
    tell(ctl, helper, LOAN, seen(LOAN, "Teaching", who=[who("Tom", "chemistry teacher")]), pick=[at["Teaching"]])
    ctl.same_person([ctl.waiting()["people"][0]["mentions"][0]["id"]])

    def compare(r):
        return {"decisions": [], "people": [{"mention": "W1", "is": "P1", "because": ""}]}
    tell(ctl, helper, LENS, seen(LENS, "Teaching", who=[who("Tom")]), pick=[at["Teaching"]], compare=compare)
    [group] = ctl.waiting()["people"]
    assert group["mentions"][0]["status"] == "unresolved" and [p.name for p in group["candidates"]] == ["Tom"]


def test_undo_of_the_session_takes_its_mentions_and_matches_along(env):
    ctl, helper, at = env
    tell(ctl, helper, LOAN, seen(LOAN, "Teaching", who=[who("Tom", "chemistry teacher")]), pick=[at["Teaching"]])
    compare = lambda r: {"decisions": [{"new_id": "N1", "action": "create", "earlier_id": "", "occasion": "E1"}]}  # noqa: E731
    sid, rec = tell(ctl, helper, LENS, seen(LENS, "Teaching", who=[who("Tom")]), pick=[at["Teaching"]], compare=compare)
    assert len(ctl.waiting()["people"][0]["mentions"]) == 2
    ctl.undo_commit(sid)
    assert [e.text for e in ctl.section_history(at["Teaching"])] == [LOAN] and len(ctl.waiting()["people"][0]["mentions"]) == 1
    assert ctl.waiting()["occasions"] == [] and ctl.store.execute("SELECT COUNT(*) FROM event_members WHERE commit_id IS NOT NULL").fetchone()[0] == 0


def test_a_note_that_fits_nowhere_waits_unfiled_and_unused(env):
    ctl, helper, at = env
    text = "I started to fold paper cranes."
    _, rec = tell(ctl, helper, text, seen(text, [], unfiled=True), pick=[at["Teaching"]])
    [note] = ctl.waiting()["unfiled"]
    assert note["text"] == text and rec["observations"] == [note["id"]] and all(not ctl.section_history(c) for c in at.values())
    assert note["id"] not in ctl.memory_index().search("paper cranes", list(at.values())).matches
    ctl.file_note(note["id"], [at["Health & Wellbeing"]])
    assert ctl.waiting()["unfiled"] == [] and by_text(ctl, at["Health & Wellbeing"], text)


def test_a_plan_told_as_done_is_not_confirmed(env):
    ctl, helper, at = env
    said = "I might return the projector on Friday."
    tell(ctl, helper, said, seen(said, "Teaching", "I return the projector on Friday.", status="planned"), pick=[at["Teaching"]])
    assert by_text(ctl, at["Teaching"], "I return the projector on Friday.").status == "tentative"


def test_a_role_with_dates_needs_the_users_words(env):
    ctl, helper, at = env
    said = "Tom taught me from March through June. In July we became colleagues."
    items = seen(said, "Teaching", time="past", who=[
        who("Tom", "teacher", words="from March through June", **{"from": "2026-03", "until": "2026-06"}),
        who("Tom", "colleague", words="In July we became colleagues", **{"from": "2026-07", "until": "2026-12"})])
    tell(ctl, helper, said, items, pick=[at["Teaching"]])
    [group] = ctl.waiting()["people"]
    ctl.same_person([m["id"] for m in group["mentions"]])
    [tom] = ctl.people()
    assert [(p["kind"], p["start_date"], p["end_date"]) for p in tom["periods"]] == [("teacher", "2026-03", "2026-06"), ("colleague", "2026-07", None)]
    assert entity_repo.held_on(tom["periods"][1], "2026-12") is not True


def test_closing_a_session_only_chat_can_fail_without_writing_twice(env, monkeypatch):
    ctl, helper, at = env
    ctl.new_session("session_only")
    ctl.set_settings(feeling=Feeling.LOST)
    ctl.select_context(at["Teaching"])
    ctl.write_journal(LOAN)
    helper.found = {"observations": observe(seen(LOAN, "Teaching", who=[who("Tom")]))}
    sid = end_session(ctl)
    revision, draft = ctl.pending_commits[sid]

    class Broken:
        """The chat's own store, whose last step fails once."""
        def __init__(self, conn):
            self.conn = conn

        def __getattr__(self, name):
            return getattr(self.conn, name)

        def execute(self, sql, *args):
            if sql == "COMMIT":
                raise OSError("interrupted")
            return self.conn.execute(sql, *args)
    with pytest.raises(OSError):
        session_commit.apply(ctl.store, Broken(ctl.mem), sid, revision, draft)
    assert ctl.session(sid)["state"] == "ended" and len(ctl.section_history(at["Teaching"])) == 1
    receipt = ctl.store.execute("SELECT record_json FROM commit_receipts").fetchone()[0]
    assert sid not in receipt and LOAN not in receipt
    ctl.save_pending_commit(sid)
    assert ctl.session(sid)["state"] == "reviewed" and len(ctl.section_history(at["Teaching"])) == 1
    assert ctl.store.execute("SELECT COUNT(*) FROM mentions").fetchone()[0] == 1
    assert ctl.store.execute("SELECT COUNT(*) FROM commit_receipts").fetchone()[0] == 0
    ctl.undo_commit(sid)
    assert ctl.section_history(at["Teaching"]) == []


def test_finishing_early_keeps_what_is_there_and_drops_a_late_answer(env):
    ctl, helper, at = env
    late, arrived = threading.Event(), []

    def slow(request):
        late.wait(5)
        arrived.append(1)
        return observe(seen(LOAN, "Teaching"))(request)
    ctl.select_context(at["Teaching"])
    ctl.write_journal(LOAN)
    helper.found = {"summary": summary("You talked about a loan."), "observations": slow}
    ctl.end_session()
    sid = ctl.current.id
    ctl.approve_processing(sid, {"summary", "observations"})
    with pytest.raises(ValueError, match="No answer"):
        ctl.finish_early(sid)
    until = time.time() + 5
    while not ctl.processing_for(sid).arrived and time.time() < until:
        ctl.jobs.drain()
        time.sleep(0.01)
    ctl.finish_early(sid)
    record = ctl.last_commit(sid)["record"]
    assert ctl.session(sid)["summary"] == "You talked about a loan." and record["jobs"] == {"summary": "done", "observations": "failed"}
    late.set()
    settle(ctl)
    assert arrived and ctl.section_history(at["Teaching"]) == [] and ctl.last_commit(sid)["record"] == record


def test_sections_the_app_used_are_proposed_and_can_be_changed(env):
    ctl, helper, at = env
    ctl.add_observation([at["Teaching"]], LOAN, "2026-11-20")
    helper.picks = ["Career", "Teaching"]
    ctl.prepare_remote("Whose projector do I have, and until when?")
    settle(ctl)
    ctl.approve_helper()
    settle(ctl)
    ctl.approve_remote()
    settle(ctl)
    ctl.end_session()
    p = ctl.processing_for(ctl.current.id)
    request = json.loads(next(j.text for j in p.jobs if j.purpose == "observations"))
    assert p.proposed and list(request["sections"].values()) == ["Teaching"]
    assert request["section_notes"] == {"C1": "Career → Teaching: The school and its people"}
    ctl.choose_sections(ctl.current.id, [])
    assert [j.purpose for j in ctl.processing_for(ctl.current.id).jobs] == ["summary"]


def test_an_overview_drafted_from_a_replaced_note_is_dropped(env):
    ctl, helper, at = env
    old = "I live in Mainz."
    ctl.add_observation([at["Teaching"]], old, "2026-01")
    now = "I moved to Trier, so I no longer live in Mainz."

    def overviews(r):
        s = r["sections"][0]
        return {"overviews": [{"section": s["id"], "text": "I live in Mainz.", "sources": [n["id"] for n in s["notes"]]}]}
    compare = lambda r: {"decisions": [{"new_id": "N1", "action": "supersede", "earlier_id": "E1", "occasion": ""}]}  # noqa: E731
    _, rec = tell(ctl, helper, now, seen(now, "Teaching", time="now"), pick=[at["Teaching"]], compare=compare, overviews=overviews)
    assert rec["replaced"] and rec["overviews"] == [] and ctl.section_overview(at["Teaching"]) is None
    kinds = [r["kind"] for r in ctl.what_changed(rec["replaced"][0])]
    assert kinds == ["change", "told"]


def test_a_corrected_month_a_repeat_and_a_later_role_keep_their_own_times(env):
    ctl, helper, at = env
    work = at["Teaching"]
    oid = ctl.add_observation([work], "Viktor told me that I interrupt people.", "2026-09")
    ctl.set_section_overview(work, "")
    said = "Correction for the record: Viktor told me about the interrupting in August, not in September."
    right = seen("Viktor told me about the interrupting in August, not in September.", "Teaching",
                 "Viktor told me in August that I interrupt people.", time="past", date="2026-08")
    fix = lambda r: {"decisions": [{"new_id": "N1", "action": "correct", "earlier_id": "E1", "occasion": ""}]}  # noqa: E731
    tell(ctl, helper, said, right, pick=[work], compare=fix)
    tell(ctl, helper, said, right, pick=[work], compare=fix)                       # said once more: nothing new
    notes = [e for e in ctl.section_history(work)]
    assert [(e.id, e.date) for e in notes] == [(oid, "2026-08")]
    before = ctl.add_observation([work], "Viktor is my mentor.", "2026-08")
    now = "Viktor is no longer my mentor, he is my manager now."
    change = lambda r: {"decisions": [{"new_id": "N1", "action": "supersede", "occasion": "",  # noqa: E731
                                       "earlier_id": next(e["id"] for e in r["earlier"] if "mentor" in e["text"])}]}
    tell(ctl, helper, now, seen(now, "Teaching", time="now"), pick=[work], compare=change)
    [story, _] = [r for r in ctl.what_changed(oid) if r["kind"] != "status"][:2]
    assert story["kind"] == "correction" and story["before"]["event_date"] == "2026-09" and story["after"]["event_date"] == "2026-08"
    assert ctl.what_changed(before)[0]["kind"] == "change" and ctl.observation(before)["text"] == "Viktor is my mentor."
    ctl.new_session()
    ctl.set_settings(feeling=Feeling.LOST)
    ctl.set_route("remote")
    helper.picks = ["Career", "Teaching"]
    ctl.prepare_remote("When did Viktor tell me that I interrupt people?")
    settle(ctl)
    if ctl.helper_prepared:
        ctl.approve_helper()
        settle(ctl)
    text = ctl.prepared.request.render()
    assert "Aug 2026" in text and "Sep 2026" not in text and "September" not in text


def test_saying_that_two_people_were_mixed_up_opens_the_question_again(env):
    ctl, helper, at = env
    a = ctl.add_observation([at["Teaching"]], LOAN)
    b = ctl.add_observation([at["Relationships"]], EVENING)
    with ctl.store:
        ma, mb = (entity_repo.insert_mention(ctl.store, o, "Tom", role=r) for o, r in ((a, "chemistry teacher"), (b, "partner")))
    ctl.same_person([ma])
    ctl.same_person([mb])
    said = "I may have mixed up the two Toms."
    sid, rec = tell(ctl, helper, said, seen(said, "Teaching"), pick=[at["Teaching"]])
    assert rec["reopened"] == 2 and {m["status"] for m in ctl.waiting()["people"][0]["mentions"]} == {"disputed"}
    ctl.undo_commit(sid)
    assert len(ctl.people()) == 2 and ctl.waiting()["people"] == []
