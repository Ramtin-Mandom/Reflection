"""One telling word leads to the note it is in: how rare a word is among the notes a message may use, and what that may and may not
do. The words, people and sections are not those of the benchmark."""
import json
import math
import shutil

import pytest

from app import contexts_repo, db, evidence, memory_index, personal_repo, retrieval
from app.controller import Controller
from app.domain import Feeling
from app.memory_index import MemoryIndex, rarity
from fakes import FakeProvider, Helper, adapters, end_session, observe, seen, settle, use_agents

pytestmark = pytest.mark.integration
FILLER = {"Workshop": "The order for the {} went out and I did the work on time.", "Friends": "I met {} and we did some work on the garden.",
          "Health": "I slept well after the {} and the work of the day."}
THINGS = ("shelves", "tables", "frames", "doors", "chairs", "windows", "stairs", "benches", "cabinets", "floors")


class World:
    def __init__(self, folder, notes=30):
        self.main, self.sub, self.folder = FakeProvider(), Helper(), folder
        self.ctl = Controller(str(folder), listener=lambda e: None, adapters=adapters(self.main, self.sub))
        use_agents(self.ctl)
        self.ids = {n: self.ctl.create_context(n) for n in FILLER}
        with self.ctl.store:
            for i in range(notes):
                name = list(FILLER)[i % 3]
                personal_repo.insert_observation(self.ctl.store, [self.ids[name]], f"{FILLER[name].format(THINGS[i % 10])} Part {i}.", f"2025-{i % 12 + 1:02d}-10")
        self.start()

    def note(self, section, text, day="2025-02-03"):
        return self.ctl.add_observation([self.ids[section]], text, day)

    def start(self, *sections):
        self.ctl.new_session()
        self.ctl.set_settings(feeling=Feeling.READY)
        for n in sections or self.ids:
            self.ctl.select_context(self.ids[n])
        self.ctl.set_route("remote")

    def ask(self, text, tags=()):
        """What the main agent is sent for a message in a new conversation."""
        self.sub.tags, self.ctl.retrieval_trace = list(tags), {}
        self.ctl.prepare_remote(text)
        settle(self.ctl)
        if self.ctl.helper_prepared:
            self.ctl.approve_helper("once")
            settle(self.ctl)
        if self.ctl.prepared:
            self.ctl.approve_remote()
            settle(self.ctl)
        names = {v: k for k, v in self.ids.items()}
        self.sections = [names[c["context"]] for c in self.ctl.retrieval_trace["choices"] if c["role"] != "out"]
        return self.main.calls[-1]["prompt"]


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.ctl.shutdown()


# ---------------------------------------------------------------- the number

def test_rarity_grows_as_fewer_notes_have_the_word_and_stays_bounded():
    counts = (420, 220, 35, 8, 1)
    values = [rarity(1000, n) for n in counts]
    assert values == sorted(values) and values[-1] > 5 * values[0] and 0 <= values[0] and values[-1] < 1
    assert rarity(1000, 1) == pytest.approx(((math.log(1001 / 2) + 1) - 1) / math.log(1001))
    assert rarity(2, 1) < retrieval.Config().distinct < rarity(12, 1) and rarity(0, 0) == 0


def test_a_word_is_counted_uncut_and_a_piece_of_an_identifier_is_none():
    assert memory_index.whole_words("The projector and the projects of X9k-abcd") == {"projec": {"projector", "project"}}


# ---------------------------------------------------------------- questions

@pytest.mark.parametrize("note, question, needed", [
    ("The carpenter from Turnhout lent me his projector until Easter.", "Whose projector do I have, and until when?", ("Turnhout", "projector", "Easter")),
    ("My aunt keeps the accordion that belongs to me.", "Where is my accordion now?", ("aunt", "accordion")),
    ("The doctor called it paresthesia and said it is harmless.", "What did I hear about paresthesia?", ("paresthesia", "harmless"))])
def test_one_rare_word_finds_its_note_without_a_tag(world, note, question, needed):
    world.note("Friends", note)
    for i in range(4):
        world.note("Workshop", f"The project for customer {i} is finished.")             # begins like "projector"
    before = len(world.main.calls), len(world.sub.calls)
    sent = world.ask(question)
    assert world.sections == ["Friends"] and all(w in sent for w in needed)
    assert (len(world.main.calls) - before[0], len(world.sub.calls) - before[1]) == (1, 1)      # the tags and the answer, nothing more


def test_an_overview_that_retells_the_note_is_no_further_occurrence(world):
    note = world.note("Workshop", "The carpenter lent me his projector until spring.")
    for n in ("Workshop", "Friends"):                                      # the other section's overview tells it as well
        with world.ctl.store:
            personal_repo.set_overview(world.ctl.store, world.ctl.context(world.ids[n]), "There is a projector on loan from the carpenter.")
    found = world.ctl.memory_index().search("Whose projector do I have?", list(world.ids.values())).rare["projec"]
    assert (found.count, found.ids) == (1, {note})
    assert "lent me his projector" in world.ask("Whose projector do I have?") and "Workshop" in world.sections


def test_inside_a_section_the_very_word_counts_more_than_one_that_begins_alike():
    notes = [personal_repo.Entry(str(i), 1, f"The project for customer {i} is finished.", f"2025-02-{i + 1:02d}") for i in range(9)]
    lent = personal_repo.Entry("x", 1, "The carpenter lent me his projector.", "2025-01-01")
    points = evidence.Ranker("Whose projector do I have?").points([*notes, lent])
    assert points["x"]["words"] == evidence.Limits().telling_word and points["0"]["words"] == evidence.Limits().weak_word


def test_a_rare_word_counts_and_a_common_one_beside_it_does_not(world):
    world.note("Health", "The kaleidoscope at the clinic calmed me.")
    sent = world.ask("What was it with the kaleidoscope and my work?")
    assert world.sections == ["Health"] and "kaleidoscope at the clinic" in sent


def test_a_common_word_opens_no_section(world):
    world.ask("How is my work?")
    assert world.sections == []


@pytest.mark.parametrize("message", ["The harpsichord on the radio was nice.", "Do harpsichords need tuning?"])
def test_a_rare_word_alone_is_no_reason_when_nothing_about_the_user_is_asked(world, message):
    world.note("Friends", "Someone at the party owned a harpsichord.")
    world.ask(message)
    assert world.sections in ([], ["Friends"]) and (world.sections == []) is ("The" not in message)


def test_two_notes_that_fit_equally_well_both_come(world):
    world.note("Friends", "I lent Piet a projector.")
    world.note("Workshop", "I lent the school a projector.")
    sent = world.ask("Who has my projector?")
    assert sorted(world.sections) == ["Friends", "Workshop"] and "lent Piet" in sent and "lent the school" in sent


def test_a_section_that_was_not_chosen_neither_answers_nor_counts(world):
    world.note("Health", "The kaleidoscope at the clinic calmed me.")
    world.start("Workshop", "Friends")
    assert "kaleidoscope at" not in world.ask("What was it with my kaleidoscope?") and world.sections == []
    trace = world.ctl.retrieval_trace["rarity"]
    for i in range(5):
        world.note("Health", f"Kaleidoscope and work, number {i}.")
    world.start("Workshop", "Friends")
    world.ask("What was it with my kaleidoscope?")
    assert world.ctl.retrieval_trace["rarity"] == trace


def test_a_wrong_tag_does_not_hide_the_note_and_a_right_one_stays_alone(world):
    world.note("Friends", "The carpenter from Turnhout lent me his projector until Easter.")
    assert "Turnhout" in world.ask("Whose projector do I have, and until when?", ["Workshop"]) and "Friends" in world.sections
    world.start()
    world.ask("Whose projector do I have, and until when?", ["Friends"])
    assert world.sections == ["Friends"]


def test_a_corrected_word_no_longer_leads_anywhere(world):
    oid = world.note("Friends", "Piet lent me his projector.")
    world.ctl.correct_observation(oid, "Piet lent me his telescope.")
    assert "Piet lent" not in world.ask("Whose projector do I have?") and world.sections == []
    world.start()
    assert "his telescope" in world.ask("Whose telescope do I have?")


def test_the_count_is_fresh_after_a_new_note_deletion_undo_and_restore(world, tmp_path):
    def found(word):
        world.start()
        world.ask(f"Whose {word} do I have?")
        return world.sections
    assert found("telescope") == []
    world.start()
    world.ctl.write_journal("Piet lent me his telescope.")
    world.sub.found = {"observations": observe(seen("Piet lent me his telescope.", "Friends"))}
    sid = end_session(world.ctl)
    assert found("telescope") == ["Friends"]
    world.ctl.undo_commit(sid)
    assert found("telescope") == []
    oid = world.note("Friends", "Piet lent me his telescope.")
    path = world.ctl.store.execute("PRAGMA database_list").fetchone()["file"]
    world.ctl.store.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    shutil.copyfile(path, tmp_path / "copy.db")
    world.ctl.delete_observation(oid)
    assert found("telescope") == []
    copy = db.connect(str(tmp_path / "copy.db"))
    try:
        r = MemoryIndex(copy).search("Whose telescope do I have?", list(world.ids.values())).rare["telesc"]
        assert (r.count, r.exact) == (1, True)
    finally:
        copy.close()


@pytest.mark.parametrize("notes", [2, 12, 900])
def test_small_and_large_records(tmp_path, notes):
    w = World(tmp_path, notes)
    try:
        oid = w.note("Friends", "The carpenter from Turnhout lent me his projector until Easter.")
        assert "Turnhout" in w.ask("Whose projector do I have, and until when?")
        trace = w.ctl.retrieval_trace["rarity"]
        assert any(r["ids"] == [oid] and r["notes"] == 1 for r in trace) and "projec" not in json.dumps(trace)
    finally:
        w.ctl.shutdown()


def test_copies_of_a_note_count_once():
    conn = db.connect()
    cid = contexts_repo.create_context(conn, "Friends")
    for i in range(4):
        personal_repo.add_observation(conn, [cid], "Piet lent me his telescope.", f"2025-01-{i + 1:02d}")
    for i in range(20):
        personal_repo.add_observation(conn, [cid], f"A walk with number {THINGS[i % 10]} {'very ' * i}long.")
    assert MemoryIndex(conn).search("Whose telescope do I have?", [cid]).rare["telesc"].count == 1
