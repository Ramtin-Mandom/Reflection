"""Section history and overviews (synthetic data)."""
import pytest

from app import contexts_repo, deletion, personal_repo as pr, sessions_repo


@pytest.fixture
def career(conn):
    cid = contexts_repo.create_context(conn, "Career", "I like quiet offices.\n\n5 Dec 2026: Applied to two places.")
    return contexts_repo.get_context(conn, cid)


def test_history_merges_the_context_text_without_inventing_dates(conn, career):
    pr.add_observation(conn, [career["id"]], "Finished school.", "2020")
    assert [(e.date, e.text) for e in pr.history(conn, career)] == [
        ("", "I like quiet offices."), ("2020", "Finished school."), ("2026-12-05", "Applied to two places.")]
    before = {e.id for e in pr.body_entries(career)}
    career["body"] += "\n\n9 Dec 2026: An interview."
    assert before < {e.id for e in pr.body_entries(career)}              # unchanged paragraphs keep their IDs


def test_long_text_is_split_into_whole_excerpts(conn, career):
    career["body"] = " ".join(f"Sentence number {n} about work." for n in range(60)) + " " + "x" * 50
    parts = pr.body_entries(career)
    assert len(parts) > 3 and all(len(p.text.encode()) <= pr.CHUNK_BYTES for p in parts)
    assert " ".join(p.text for p in parts) == career["body"]


def test_correction_and_change_over_time_are_different(conn, career):
    oid = pr.add_observation(conn, [career["id"]], "I work at the library.", "2026-03")
    pr.correct_observation(conn, oid, text="I work at the archive.", expected_version=1)
    with pytest.raises(pr.Conflict):
        pr.correct_observation(conn, oid, text="Late edit", expected_version=1)
    assert pr.revisions(conn, oid)[0]["old"] == {"text": "I work at the library."}
    pr.add_change(conn, oid, "I left the archive.", "2026-06")
    texts = [e.text for e in pr.history(conn, career) if e.source == "observation"]
    assert texts == ["I work at the archive.", "I left the archive."]
    pr.delete_observation(conn, oid)
    assert pr.revisions(conn, oid) == []                                 # no trace left in the revisions


def test_dates_are_checked(conn, career):
    assert pr.clean_date("2026-05") == ("2026-05", "month") and pr.clean_date("") == (None, "unknown")
    for bad in ("2026-13", "yesterday", "2026-02-30"):
        with pytest.raises(ValueError):
            pr.add_observation(conn, [career["id"]], "x", bad)


def test_overview_goes_stale_when_the_section_changes(conn, career):
    pr.set_overview(conn, career, "Looking for a quiet job.")
    assert not pr.overview(conn, career)["stale"]
    pr.add_observation(conn, [career["id"]], "Got an offer.")
    assert pr.overview(conn, career)["stale"]
    pr.set_overview(conn, career, "Choosing between offers.")
    assert not pr.overview(conn, career)["stale"]
    contexts_repo.update_context(conn, career["id"], body="Changed")
    assert pr.overview(conn, contexts_repo.get_context(conn, career["id"]))["stale"]


def test_a_commit_stores_each_source_once(conn, career):
    a = pr.add_observation(conn, [career["id"]], "One", commit_id="c1", source_key="T1")
    assert pr.add_observation(conn, [career["id"]], "One", commit_id="c1", source_key="T1") == a


def test_items_and_relations(conn, career):
    a = pr.add_item(conn, "strategy", "Morning walks", [career["id"]])
    b = pr.add_item(conn, "difficulty", "Racing thoughts", [career["id"]], origin="model_inference")
    assert {i["title"]: i["status"] for i in pr.list_items(conn, career["id"])} == {
        "Morning walks": "confirmed", "Racing thoughts": "tentative"}
    pr.relate(conn, a, b, "helps with")
    assert pr.relations(conn, b)[0]["status"] == "tentative"
    pr.delete_item(conn, a)
    assert pr.relations(conn, b) == []


@pytest.mark.parametrize("keep", [False, True])
def test_deleting_a_chat_handles_what_came_from_it(conn, career, keep):
    sid = sessions_repo.create_session(conn, "Chat", "saved")
    derived = pr.add_observation(conn, [career["id"]], "Said in the chat", origin="user_statement", session_id=sid)
    mine = pr.add_observation(conn, [career["id"]], "Written by me")
    assert [d["text"] for d in deletion.preview(conn, conn, sid)["derived_only"]] == ["Said in the chat"]
    deletion.delete_session(conn, conn, sid, keep_derived=keep)
    assert (pr.observation(conn, derived) is not None) == keep and pr.observation(conn, mine)
    assert conn.execute("SELECT COUNT(*) FROM personal_evidence WHERE session_id = ?", (sid,)).fetchone()[0] == 0


def test_deleting_the_last_section_removes_its_entries(conn, career):
    other = contexts_repo.create_context(conn, "Home")
    pr.add_observation(conn, [career["id"]], "Only here")
    both = pr.add_observation(conn, [career["id"], other], "In both")
    assert pr.only_in_context(conn, career["id"]) == 1
    contexts_repo.delete_context(conn, career["id"])
    pr.delete_unlinked(conn)
    assert [r["id"] for r in conn.execute("SELECT id FROM personal_observations")] == [both]
