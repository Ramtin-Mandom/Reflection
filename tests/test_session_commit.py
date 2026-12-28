"""End session as a commit (app/session_commit.py): the one-transaction apply, its repetition and Undo. In-memory
databases and synthetic text only."""
import json

import pytest

from app import contexts_repo, db, goals_repo, mental_repo, personal_repo
from app import proposals as proposals_mod
from app import session_commit as sc
from app import sessions_repo as srepo


def make_world(conn, persistence="saved", session_conn=None):
    session_conn = session_conn or conn
    study = contexts_repo.create_context(conn, "Study", "Second year of statistics.")
    home = contexts_repo.create_context(conn, "Home", "I live with two flatmates.")
    exam = goals_repo.create_goal(conn, "Pass the statistics exam", [study],
                                  milestones=[{"title": "Book the exam"}, {"title": "Do a mock test"}])
    sid = srepo.create_session(session_conn, "Monday evening", persistence)
    srepo.add_turn(session_conn, sid, "user", "I booked the exam for June.", "{}", "answered")
    srepo.add_turn(session_conn, sid, "assistant", "How does that feel?", "{}", "reply")
    srepo.set_state(session_conn, sid, "ended")
    rev = srepo.bump_revision(session_conn, sid)
    return {"study": study, "home": home, "exam": exam, "sid": sid, "rev": rev,
            "ms": goals_repo.list_milestones(conn, exam)}


GOALS = [{"goal": {"id": "g", "text": "Pass the statistics exam", "status": "active"},
          "milestones": [{"id": "m-book", "title": "Book the exam", "status": "open"},
                         {"id": "m-mock", "title": "Do a mock test", "status": "open"}]}]


def test_a_reported_milestone_is_added_when_the_model_also_names_it():
    draft = sc.Draft(summary="You booked the exam for June and felt relieved.")
    sc.add_reported_milestones(draft, ["I booked the exam this morning!"], GOALS)
    assert draft.goals == [{"goal_id": "g", "name": "Pass the statistics exam", "note": "", "met": ["m-book"]}]


def test_a_report_alone_or_the_model_alone_is_not_enough():
    draft = sc.Draft(summary="You talked about your sister's holiday.")
    sc.add_reported_milestones(draft, ["My sister booked a trip to Spain"], GOALS)
    assert draft.goals == []
    draft = sc.Draft(summary="You booked the exam.")                 # nobody said so in a user message
    sc.add_reported_milestones(draft, ["I feel tired"], GOALS)
    assert draft.goals == []


def test_a_milestone_the_model_already_marked_isnt_added_twice():
    draft = sc.Draft(summary="You booked the exam.",
                     goals=[{"goal_id": "g", "name": "Pass", "note": "I booked it.", "met": ["m-book"]}])
    sc.add_reported_milestones(draft, ["I booked the exam"], GOALS)
    assert draft.goals[0]["met"] == ["m-book"]


# ---------------------------------------------------------------- apply

BOOKED = "I booked the exam for June."


def entry(w, text=BOOKED, contexts=("study",), **kw):
    return {"key": f"T1:{text}", "text": text, "title": "The exam", "category": "life_event",
            "context_ids": [w[c] for c in contexts], "date": "2026-12-06", "origin": "user_statement",
            "status": "confirmed", "stance": "support", "turn_id": w["turn"], "start": 0, "end": len(BOOKED), **kw}


def feeling(w, **kw):
    return {"fields": {"day": "2026-12-06", "emotions": ["Relieved"], "words": "I feel relieved.", **kw},
            "status": "confirmed", "source": "conversation", "turn_id": w["turn"]}


def draft_for(w, **kw):
    base = {"summary": "You booked the exam.", "observations": [entry(w)], "feelings": [feeling(w)],
            "goals": [{"goal_id": w["exam"], "name": "Pass", "note": "Booked it.", "met": [w["ms"][0]["id"]]}],
            "log": {"topics": ["The exam"]}, "jobs": {"summary": "done", "observations": "done"}}
    return sc.Draft(**base | kw)


def world(conn, *args, **kw):
    w = make_world(conn, *args, **kw)
    w["turn"] = srepo.list_turns(kw.get("session_conn") or conn, w["sid"])[0]["id"]
    return w


def count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def texts(conn, cid):
    return [e.text for e in personal_repo.history(conn, contexts_repo.get_context(conn, cid)) if e.source != "context"]


def again(conn, w, draft):
    """The same session, continued and ended once more."""
    srepo.set_state(conn, w["sid"], "ended")
    return sc.apply(conn, conn, w["sid"], srepo.bump_revision(conn, w["sid"]), draft)


def test_apply_writes_everything_and_closes_the_session(conn):
    w = world(conn)
    proposals_mod.save_chat_proposals(conn, w["sid"], w["turn"], [{"kind": "goal_note", "payload": {}}])
    commit = sc.apply(conn, conn, w["sid"], w["rev"], draft_for(w), "2026-12-06")
    study = contexts_repo.get_context(conn, w["study"])
    assert study["body"] == "Second year of statistics." and texts(conn, w["study"]) == [BOOKED]     # text untouched
    evidence = conn.execute("SELECT * FROM personal_evidence").fetchone()
    assert (evidence["session_id"], evidence["turn_id"], evidence["end_pos"]) == (w["sid"], w["turn"], len(BOOKED))
    [e] = mental_repo.entries(conn, "2026-12-06", "2026-12-06")
    assert e["source"] == "conversation" and e["commit_id"] == commit["id"]
    assert [n["note"] for n in goals_repo.list_progress(conn, w["exam"])] == ["Booked it."]
    assert goals_repo.get_milestone(conn, w["ms"][0]["id"])["status"] == "met"
    s = srepo.get_session(conn, w["sid"])
    assert (s["state"], s["summary"], s["committed_seq"]) == ("reviewed", "You booked the exam.", 2)
    log = conn.execute("SELECT * FROM session_logs").fetchone()
    assert (log["first_seq"], log["last_seq"], log["status"]) == (1, 2, "complete")
    rec = commit["record"]
    assert rec["unconfirmed"] == ["goal_note"]                    # a chat suggestion nobody confirmed
    assert BOOKED not in commit["record_json"] and "relieved" not in commit["record_json"]           # IDs only
    assert proposals_mod.list_chat_proposals(conn, w["sid"], ("pending",)) == []
    assert conn.execute("SELECT session_id FROM evidence").fetchone()[0] == w["sid"]
    d = sc.details(conn, conn, commit)
    assert [(x["name"], x["entries"][0]["text"]) for x in d["sections"]] == [("Study", BOOKED)]
    assert d["notes"] == [{"goal": "Pass the statistics exam", "text": "Booked it."}] and d["log"]["topics"]


def test_writing_the_same_commit_twice_changes_nothing(conn):
    w = world(conn)
    draft = draft_for(w)
    first = sc.apply(conn, conn, w["sid"], w["rev"], draft)
    tables = ("personal_observations", "mental_entries", "progress", "session_commits", "session_logs")
    before = [count(conn, t) for t in tables]
    assert sc.apply(conn, conn, w["sid"], w["rev"], draft)["id"] == first["id"]
    assert [count(conn, t) for t in tables] == before == [1] * 5


def test_apply_refuses_a_changed_session(conn):
    w = world(conn)
    srepo.bump_revision(conn, w["sid"])                         # returned to the chat meanwhile
    with pytest.raises(sc.CommitConflict):
        sc.apply(conn, conn, w["sid"], w["rev"], draft_for(w))
    assert texts(conn, w["study"]) == []


@pytest.mark.parametrize("persistence", ["saved", "session_only"])
def test_apply_rolls_back_everything_on_failure(conn, persistence):
    session_conn = conn if persistence == "saved" else db.connect(":memory:")
    w = world(conn, persistence, session_conn=session_conn)
    session_conn.execute("CREATE TRIGGER no_logs BEFORE INSERT ON session_logs BEGIN SELECT RAISE(ABORT, 'full'); END")
    with pytest.raises(Exception, match="full"):                # the last step fails
        sc.apply(conn, session_conn, w["sid"], w["rev"], draft_for(w))
    assert texts(conn, w["study"]) == [] and count(conn, "mental_entries") == 0
    assert goals_repo.list_progress(conn, w["exam"]) == [] and count(session_conn, "session_commits") == 0
    assert srepo.get_session(session_conn, w["sid"])["state"] == "ended"


def test_a_deleted_context_is_skipped(conn):
    w = world(conn)
    commit = sc.apply(conn, conn, w["sid"], w["rev"], draft_for(w, observations=[
        entry(w), entry(w, "About something else.", ()) | {"context_ids": ["gone"]}]))
    assert commit["record"]["skipped"] == ["an entry whose context was deleted"]
    assert len(commit["record"]["observations"]) == 1


def test_one_event_in_two_contexts_is_stored_once(conn):
    w = world(conn)
    sc.apply(conn, conn, w["sid"], w["rev"], draft_for(w, observations=[entry(w, contexts=("study", "home"))]))
    assert texts(conn, w["study"]) == texts(conn, w["home"]) == [BOOKED] and count(conn, "personal_observations") == 1


def test_a_partial_result_is_marked_as_such(conn):
    w = world(conn)
    sc.apply(conn, conn, w["sid"], w["rev"], draft_for(w, jobs={"summary": "done", "observations": "failed"}))
    assert conn.execute("SELECT status FROM session_logs").fetchone()[0] == "partial"


def test_continued_session_appends_its_summary(conn):
    w = world(conn)
    sc.apply(conn, conn, w["sid"], w["rev"], sc.Draft(summary="First part."))
    again(conn, w, sc.Draft(summary="Second part."))
    assert srepo.get_session(conn, w["sid"])["summary"] == "First part.\n\nSecond part."


# ---------------------------------------------------------------- relations to earlier entries

def earlier(conn, w, text="Exams make me nervous.", day="2026-05-01"):
    oid = personal_repo.add_observation(conn, [w["study"]], text, day)
    return oid, {"id": oid, "version": 1}


def test_the_same_statement_adds_a_source_not_an_entry(conn):
    w = world(conn)
    oid, ref = earlier(conn, w)
    commit = sc.apply(conn, conn, w["sid"], w["rev"], draft_for(w, observations=[
        entry(w, "Exams make me nervous.", action="same", **{"with": ref})]))
    assert texts(conn, w["study"]) == ["Exams make me nervous."] and len(commit["record"]["evidence"]) == 1
    sc.undo(conn, conn, w["sid"])
    assert count(conn, "personal_evidence") == 0 and texts(conn, w["study"]) == ["Exams make me nervous."]


def test_a_contradiction_keeps_both_entries_side_by_side(conn):
    w = world(conn)
    oid, ref = earlier(conn, w)
    commit = sc.apply(conn, conn, w["sid"], w["rev"], draft_for(w, observations=[
        entry(w, "This exam felt easy.", action="contradict", stance="contradict", **{"with": ref})]))
    a, b = (personal_repo.observation(conn, i) for i in (oid, commit["record"]["observations"][0]))
    assert a["item_id"] == b["item_id"] and b["stance"] == "contradict"
    assert (a["text"], a["version"], a["status"]) == ("Exams make me nervous.", 1, "confirmed")
    [item] = personal_repo.list_items(conn, w["study"])
    assert item["status"] == "tentative" and item["origin"] == "model_inference"
    sc.undo(conn, conn, w["sid"])
    assert personal_repo.list_items(conn) == [] and personal_repo.observation(conn, oid)["item_id"] is None


def test_a_connection_links_two_groups_and_is_not_confirmed(conn):
    w = world(conn)
    _, ref = earlier(conn, w)
    sc.apply(conn, conn, w["sid"], w["rev"], draft_for(w, observations=[
        entry(w, "I sleep badly before tests.", action="relate", **{"with": ref})]))
    assert len(personal_repo.list_items(conn)) == 2
    assert conn.execute("SELECT status FROM personal_relations").fetchone()[0] == "tentative"
    sc.undo(conn, conn, w["sid"])
    assert count(conn, "personal_relations") == 0 and personal_repo.list_items(conn) == []


def test_an_entry_changed_since_the_comparison_is_left_alone(conn):
    w = world(conn)
    oid, ref = earlier(conn, w)
    personal_repo.correct_observation(conn, oid, "Oral exams make me nervous.")            # on another device
    commit = sc.apply(conn, conn, w["sid"], w["rev"], draft_for(w, observations=[
        entry(w, "Exams make me nervous.", action="same", **{"with": ref})]))
    assert len(commit["record"]["observations"]) == 1 and personal_repo.list_items(conn) == []
    assert personal_repo.observation(conn, oid)["text"] == "Oral exams make me nervous."


# ---------------------------------------------------------------- overviews

def overview_of(conn, w):
    view = personal_repo.overview(conn, contexts_repo.get_context(conn, w["study"]))
    return view and (view["overview"], view["origin"], view["stale"])


def test_a_generated_overview_cites_new_entries_and_never_replaces_the_users_own(conn):
    w = world(conn)
    made = {"context_id": w["study"], "text": "The exam is booked.", "sources": [entry(w)["key"]]}
    commit = sc.apply(conn, conn, w["sid"], w["rev"], draft_for(w, overviews=[made]))
    assert overview_of(conn, w) == ("The exam is booked.", "model_inference", False)
    view = personal_repo.overview(conn, contexts_repo.get_context(conn, w["study"]))
    assert json.loads(view["sources_json"]) == commit["record"]["observations"]
    personal_repo.set_overview(conn, contexts_repo.get_context(conn, w["study"]), "In my own words.")
    again(conn, w, draft_for(w, overviews=[made]))
    assert overview_of(conn, w) == ("In my own words.", "user_entry", True)    # stale: something new came in


def test_deleting_a_cited_entry_drops_the_generated_overview(conn):
    w = world(conn)
    made = {"context_id": w["study"], "text": "The exam is booked.", "sources": [entry(w)["key"]]}
    commit = sc.apply(conn, conn, w["sid"], w["rev"], draft_for(w, overviews=[made]))
    personal_repo.delete_observation(conn, commit["record"]["observations"][0])
    assert overview_of(conn, w) is None


# ---------------------------------------------------------------- undo

def test_undo_takes_back_entries_feelings_notes_and_milestones(conn):
    w = world(conn)
    made = {"context_id": w["study"], "text": "The exam is booked.", "sources": [entry(w)["key"]]}
    sc.apply(conn, conn, w["sid"], w["rev"], draft_for(w, overviews=[made]))
    out = sc.undo(conn, conn, w["sid"])
    assert out == {"restored": ["Study"], "kept": [], "notes": 1, "milestones": 1, "entries": 1, "feelings": 1}
    assert texts(conn, w["study"]) == [] and count(conn, "mental_entries") == 0 and overview_of(conn, w) is None
    assert goals_repo.list_progress(conn, w["exam"]) == []
    assert goals_repo.get_milestone(conn, w["ms"][0]["id"])["status"] == "open"
    assert sc.latest(conn, w["sid"])["undone_utc"]
    assert conn.execute("SELECT status FROM session_logs").fetchone()[0] == "undone"
    with pytest.raises(ValueError):
        sc.undo(conn, conn, w["sid"])                            # once only
    assert srepo.get_session(conn, w["sid"])["summary"] == "You booked the exam."    # the summary stays


def test_undo_keeps_what_the_user_changed_since(conn):
    w = world(conn)
    commit = sc.apply(conn, conn, w["sid"], w["rev"], draft_for(w, observations=[entry(w), entry(w, "Second.")]))
    first, second = commit["record"]["observations"]
    personal_repo.correct_observation(conn, first, "I booked it for July.")
    mental_repo.update(conn, commit["record"]["feelings"][0], day="2026-12-06", emotions=["Calm"])
    out = sc.undo(conn, conn, w["sid"])
    assert out["kept"] == ["Study", "Mental State"] and out["restored"] == [] and out["entries"] == 1
    assert texts(conn, w["study"]) == ["I booked it for July."] and count(conn, "mental_entries") == 1


def test_undo_still_restores_paragraphs_added_by_earlier_versions(conn):
    w = world(conn)
    commit = sc.apply(conn, conn, w["sid"], w["rev"], sc.Draft(summary="Old."))
    contexts_repo.update_context(conn, w["study"], body="Second year of statistics.\n\n6 Dec 2026: Booked.")
    old = {"contexts": [{"id": w["study"], "name": "Study", "text": "Booked.", "before_version": 1, "after_version": 2,
                         "before_body": "Second year of statistics."}],
           "notes": [], "milestones": [], "skipped": [], "unconfirmed": []}
    with conn:
        conn.execute("UPDATE session_commits SET record_json = ? WHERE id = ?", (json.dumps(old), commit["id"]))
    assert sc.details(conn, conn, sc.latest(conn, w["sid"]))["sections"][0]["entries"][0]["text"] == "Booked."
    assert sc.undo(conn, conn, w["sid"])["restored"] == ["Study"]
    assert contexts_repo.get_context(conn, w["study"])["body"] == "Second year of statistics."


def test_a_session_only_commit_leaves_no_trace_of_the_chat_on_disk(conn):
    mem = db.connect(":memory:")
    try:
        w = world(conn, "session_only", session_conn=mem)
        commit = sc.apply(conn, mem, w["sid"], w["rev"], draft_for(w))
        assert texts(conn, w["study"]) == [BOOKED]
        assert count(conn, "session_commits") == count(conn, "session_logs") == 0
        for table in ("evidence", "personal_evidence"):
            row = conn.execute(f"SELECT session_id, turn_id, note FROM {table}").fetchone()
            assert row["session_id"] is None and row["turn_id"] is None and "session-only" in row["note"]
        assert conn.execute("SELECT session_id FROM mental_entries").fetchone()[0] is None
        assert sc.apply(conn, mem, w["sid"], w["rev"], draft_for(w, commit_id=commit["id"]))["id"] == commit["id"]
        sc.undo(conn, mem, w["sid"])
        assert texts(conn, w["study"]) == []
    finally:
        mem.close()
