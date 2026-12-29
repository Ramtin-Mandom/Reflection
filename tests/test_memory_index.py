"""The local index: it follows every change of the record, looks only where it may and never guesses."""
import sqlite3
from datetime import date

import pytest

from app import backup, contexts_repo, db, goals_repo, mental_repo, personal_repo
from app.memory_index import MemoryIndex


@pytest.fixture
def world():
    conn = db.connect()
    ids = {n: contexts_repo.create_context(conn, n, body) for n, body in (
        ("Choir", "I sing alto."), ("Garden", ""), ("Clinic", "I work three days at the clinic.\n\n4 May 2026: My manager is Odile."))}
    return conn, MemoryIndex(conn), ids


def note(conn, text, *contexts, day="2026-05-02", **kw):
    return personal_repo.add_observation(conn, contexts, text, day, **kw)


def ids_found(index, message, *contexts):
    return set(index.search(message, contexts).matches)


def test_a_match_carries_what_a_request_needs(world):
    conn, index, c = world
    oid = note(conn, "I planted tomatoes with Piotr.", c["Garden"], origin="model_inference", status="tentative")
    m = index.search("How are Piotr and the tomatoes?", [c["Garden"]]).matches[oid]
    assert (m.record.ref, m.record.kind, m.record.contexts) == (f"entry:{oid}@1", "observation", {c["Garden"]})
    assert (m.record.date, m.record.status, m.record.origin) == ("2026-05-02", "tentative", "model_inference")
    assert m.names == {"piotr"} and m.words
    assert ids_found(index, "Is Odile in today?", c["Clinic"]) and not ids_found(index, "Is Odile in today?", c["Garden"], c["Choir"])


def test_every_kind_of_source_is_found(world):
    conn, index, c = world
    goal = goals_repo.create_goal(conn, "Sing the requiem", [c["Choir"]], milestones=[{"title": "Learn the fugue"}])
    personal_repo.set_overview(conn, contexts_repo.get_context(conn, c["Garden"]), "The greenhouse is my refuge.")
    item = personal_repo.add_item(conn, "strategy", "Humming before rehearsal", [c["Choir"]])
    oid = note(conn, "It calmed me.", c["Choir"])
    with conn:
        personal_repo.assign_item(conn, oid, item)
    found = index.search("the fugue, the greenhouse and humming", c.values()).matches
    assert {m.record.kind for m in found.values()} == {"goal", "overview", "theme"}
    assert f"goal:{goal}" in found and found[f"theme:{item}"].record.notes == (oid,) and found[f"theme:{item}"].record.ref == ""


def test_the_index_follows_each_change(world):
    conn, index, c = world
    oid = note(conn, "The tenor called about the concert.", c["Choir"])
    assert ids_found(index, "the tenor", c["Choir"]) == {oid}
    personal_repo.correct_observation(conn, oid, text="The organist called about the concert.")
    assert not ids_found(index, "the tenor", c["Choir"]) and ids_found(index, "the organist", c["Choir"]) == {oid}
    assert index.records[oid].ref == f"entry:{oid}@2"
    for status in ("disputed", "archived"):
        personal_repo.set_observation_status(conn, oid, status)
        assert not ids_found(index, "the organist", c["Choir"])
    personal_repo.set_observation_status(conn, oid, "confirmed")
    assert ids_found(index, "the organist", c["Choir"])
    personal_repo.correct_observation(conn, oid, context_ids=[c["Garden"]])
    assert not ids_found(index, "the organist", c["Choir"]) and ids_found(index, "the organist", c["Garden"])
    personal_repo.delete_observation(conn, oid)
    assert oid not in index.search("the organist", c.values()).matches and oid not in index.records


def test_goals_overviews_and_sections_come_and_go(world):
    conn, index, c = world
    goal = goals_repo.create_goal(conn, "Rebuild the greenhouse", [c["Garden"]], milestones=[{"title": "Buy glass"}])
    assert ids_found(index, "the glass", c["Garden"]) == {f"goal:{goal}"}
    goals_repo.set_milestone_status(conn, goals_repo.list_milestones(conn, goal)[0]["id"], "met")
    goals_repo.complete_goal(conn, goal)
    assert not ids_found(index, "the glass", c["Garden"])
    context = contexts_repo.get_context(conn, c["Garden"])
    personal_repo.set_overview(conn, context, "The orchard is young.")
    assert ids_found(index, "the orchard", c["Garden"])
    note(conn, "I pruned.", c["Garden"])                                 # makes the overview stale
    assert not ids_found(index, "the orchard", c["Garden"])
    contexts_repo.update_context(conn, c["Garden"], body="We keep bees.")
    assert ids_found(index, "the bees", c["Garden"])
    contexts_repo.delete_context(conn, c["Garden"])
    personal_repo.delete_unlinked(conn)
    assert not [r for r in index.search("bees orchard pruned", c.values()).matches]
    index.refresh()
    assert not any(c["Garden"] in r.contexts for r in index.records.values())


def test_only_what_changed_is_read_again(world):
    conn, index, c = world
    ids = [note(conn, f"Rehearsal number {i} went well.", c["Choir"]) for i in range(30)]
    index.refresh()
    assert index.refresh() == 0
    kept = index.records[ids[0]]
    personal_repo.correct_observation(conn, ids[7], text="Rehearsal seven was cancelled.")
    assert index.refresh() == 1 and index.records[ids[0]] is kept


def test_a_write_that_is_rolled_back_leaves_no_trace(world):
    conn, index, c = world
    with pytest.raises(sqlite3.Error):
        with conn:
            personal_repo.insert_observation(conn, [c["Choir"]], "The soprano left.", "2026-05-02")
            assert ids_found(index, "the soprano", c["Choir"])
            conn.execute("INSERT INTO nowhere VALUES(1)")
    assert not ids_found(index, "the soprano", c["Choir"])


def test_another_connection_and_a_restored_backup_are_seen(tmp_path):
    path = str(tmp_path / "a.db")
    conn, other = db.connect(path), db.connect(path)
    cid = contexts_repo.create_context(conn, "Choir")
    index = MemoryIndex(conn)
    assert not ids_found(index, "the bassoon", cid)
    note(other, "The bassoon broke.", cid)
    assert ids_found(index, "the bassoon", cid)
    backup.backup_to(conn, str(tmp_path / "b.db"))
    personal_repo.delete_observation(conn, next(iter(index.records)))
    assert not ids_found(index, "the bassoon", cid)
    restored = db.connect(str(tmp_path / "b.db"))
    assert ids_found(MemoryIndex(restored), "the bassoon", cid)
    for x in (conn, other, restored):
        x.close()


def test_mental_state_is_never_part_of_it(world):
    conn, index, c = world
    mental_repo.add(conn, day=date.today().isoformat(), emotions=["Lonely"], words="Nobody came to the vernissage.")
    assert not ids_found(index, "the vernissage, lonely", *c.values())
    assert not any("vernis" in w for r in index.records.values() for w in r.words)


def test_a_section_that_is_not_allowed_changes_nothing(world):
    conn, index, c = world
    note(conn, "Ilka lent me a spade.", c["Garden"])
    alone = index.search("What did Ilka lend me?", [c["Garden"]])
    for i in range(6):
        note(conn, f"Ilka told me secret {i} about the spade.", c["Clinic"])
    both = index.search("What did Ilka lend me?", [c["Garden"]])
    assert (alone.total, alone.where, alone.names) == (both.total, both.where, both.names)


def test_names_and_aliases_are_only_what_the_notes_state(world):
    conn, index, c = world
    a = note(conn, "I met Roberta, also called Bobbie, at the gate.", c["Garden"])
    b = note(conn, "Then Roberta brought seeds.", c["Garden"])
    assert ids_found(index, "Has Bobbie written?", c["Garden"]) == {a, b}
    found = index.search("Has Robin written?", [c["Garden"]])
    assert found.names == {} and not found.matches                       # nothing similar is taken for the same person
    note(conn, "Sowing went well.", c["Garden"])
    assert "sowing" not in index.search("Sowing again.", [c["Garden"]]).names      # it only starts a sentence
    assert index.search("i saw bobbie", [c["Garden"]]).names                       # written without a capital
