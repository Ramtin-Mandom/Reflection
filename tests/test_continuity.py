"""What earlier sessions leave for a message that names nothing. Real End sessions with a stand-in sub-agent; the people and
wordings are not those of the benchmark."""
import pytest

from app import continuity, personal_repo, recall, retrieval
from fakes import FakeProvider, Helper, adapters, end_session, observe, seen, settle, summary, use_agents
from app.controller import Controller
from app.domain import Feeling

pytestmark = pytest.mark.integration


class World:
    def __init__(self, path):
        self.main, self.helper = FakeProvider(), Helper()
        self.ctl = Controller(str(path), adapters=adapters(self.main, self.helper))
        use_agents(self.ctl)
        self.ids = {n: self.ctl.create_context(n) for n in ("Pottery", "Flat", "Brother")}

    def open(self, *sections, persistence="saved"):
        self.ctl.new_session(persistence)
        self.ctl.set_settings(feeling=Feeling.READY)
        for n in sections or self.ids:
            self.ctl.select_context(self.ids[n])

    def past(self, message, section, *notes, questions=(), sections=()):
        """A whole earlier session: one message, its notes (exact parts of it) and what the log says is open."""
        self.open(*(sections or (section,)))
        self.helper.found = {"summary": summary(questions=list(questions)),
                             "observations": observe(*(seen(n, section) for n in notes or [message]))}
        self.ask(message)
        sid = end_session(self.ctl)
        assert self.ctl.session(sid)["state"] == "reviewed"
        return sid

    def ask(self, message, tags=()):
        self.helper.tags = list(tags)
        self.ctl.retrieval_trace = {}
        self.ctl.prepare_remote(message)
        settle(self.ctl)
        if self.ctl.prepared_helper():
            self.ctl.approve_helper("session")
            settle(self.ctl)
        if self.ctl.prepared:
            self.ctl.approve_remote()
            settle(self.ctl)
        return self.main.calls[-1]["prompt"]


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.ctl.shutdown()


@pytest.mark.parametrize("message, kind", [
    ("Where were we?", "last"), ("What did we settle on last time?", "last"), ("As we discussed, I went.", "last"),
    ("What usually gets me going?", "worked"), ("I can't get started today.", "worked"), ("Which exercise helped me?", "worked"),
    ("What was I supposed to send?", "open"), ("What is still open?", "open"), ("Which of it is planned, which is done?", "open"),
    ("What do you know about the way I argue?", "self"), ("How do I usually react to that?", "self"),
    ("What works against moss on a roof?", ""), ("What is planned for the Olympics?", ""), ("The kiln is hot.", ""),
    ("Is the shop open on Monday?", ""), ("Thanks, that's all for today.", ""), ("I am tired.", "")])
def test_which_messages_lean_on_earlier_conversations(message, kind):
    assert continuity.wanted(message) == kind


def test_a_question_that_names_nothing_finds_the_last_session(world):
    world.past("I agreed with the landlord on a new boiler. I will send him the photos.", "Flat",
               "I agreed with the landlord on a new boiler.", "I will send him the photos.")
    world.open()
    text = world.ask("Where were we?")
    assert "new boiler" in text and "send him the photos" in text and "Flat" in text and "Pottery" not in text


def test_done_and_planned_come_together_and_a_done_plan_is_not_open_any_more(world):
    world.past("I will order the red glaze samples.", "Pottery")
    world.past("I ordered the red glaze samples. I will book the studio kiln.", "Pottery", "I ordered the red glaze samples.",
               "I will book the studio kiln.")
    world.open()
    text = world.ask("What is done and what is only planned?")
    assert "I ordered the red glaze samples." in text and "I will book the studio kiln." in text
    assert "I will order the red glaze" not in text


def test_an_old_strategy_is_found_however_long_ago_it_was(world):
    ctl = world.ctl
    ctl.add_observation([world.ids["Pottery"]], "I put on the radio and wedged clay for ten minutes. It got me going again.", "2023-02")
    for n in range(12):
        ctl.add_observation([world.ids["Pottery"]], f"Glaze test {n} came out of the kiln and looked rather ordinary to me.", f"2025-{n % 12 + 1:02d}")
    world.open()
    assert "wedged clay" in world.ask("I can't get started. What usually helps me?")


def test_several_places_that_fit_equally_well_all_get_a_turn(world):
    ctl = world.ctl
    for n in range(4):
        ctl.add_observation([world.ids["Pottery"]], f"Listening to record number {n} calmed me at the wheel.", "2026-01-05")
    ctl.add_observation([world.ids["Brother"]], "Writing him a letter first helped us talk.", "2025-01-05")
    world.open()
    text = world.ask("What usually helps me?")
    assert "Pottery" in text and "Writing him a letter" in text


def test_only_selected_sections_and_never_mental_state(world):
    world.past("I agreed with my brother to split the cost.", "Brother", questions=["Who pays for the van?"])
    world.ctl.add_check_in(emotions=["Lonely"], words="Nobody asked about the vase.")
    world.open("Flat", "Pottery")
    text = world.ask("What did we decide last time?")
    assert "split the cost" not in text and "van" not in text and "vase" not in text
    world.open("Brother", "Flat")
    text = world.ask("What did we decide last time?")
    assert "split the cost" in text and "Who pays for the van?" in text and "not confirmed by the user" in text and "vase" not in text


def test_what_was_undone_corrected_or_deleted_does_not_come_back(world):
    ctl = world.ctl
    sid = world.past("I agreed with the landlord on a new boiler.", "Flat", questions=["When does the boiler come?"])
    oid = ctl.last_commit(sid)["record"]["observations"][0]
    ctl.correct_observation(oid, text="I agreed with the landlord on a used boiler.")
    world.open()
    text = world.ask("What did we agree last time?")
    assert "a used boiler" in text and "new boiler" not in text and "When does the boiler" not in text
    ctl.delete_observation(oid)
    world.open()
    assert "boiler" not in world.ask("What did we agree last time?")
    sid = world.past("I agreed with my brother to meet monthly.", "Brother", questions=["Where will we meet?"])
    ctl.undo_commit(sid)
    world.open()
    assert "monthly" not in world.ask("What did we agree last time?") and "Where will we meet" not in world.main.calls[-1]["prompt"]


def test_nothing_is_added_where_it_does_not_belong(world):
    world.past("I agreed with the landlord on a new boiler.", "Flat", questions=["When does it come?"])
    world.open()
    for message in ("How do glaciers move?", "Good night, thanks for today."):
        assert "boiler" not in world.ask(message) and "When does it come" not in world.main.calls[-1]["prompt"]
    world.ctl.set_helper_mode("none")
    assert "boiler" not in world.ask("Where were we?")
    world.ctl.new_session("saved")
    world.ctl.set_mode("yapping")
    world.ctl.set_settings(feeling=Feeling.READY)
    assert "boiler" not in world.ask("Where were we?")


def test_what_the_provider_has_is_not_sent_again(world):
    world.past("I agreed with the landlord on a new boiler.", "Flat", questions=["When does it come?"])
    world.open()
    first, second = world.ask("Where were we?"), world.ask("What did we decide last time?")
    assert "new boiler" in first and "When does it come?" in first
    assert "new boiler" not in second and "When does it come?" not in second


def test_a_new_open_question_is_reviewed_like_any_other_source(world):
    world.past("I agreed with the landlord on a new boiler.", "Flat", questions=["When does it come?"])
    world.open()
    world.helper.tags = []
    world.ctl.prepare_remote("Where were we?")
    settle(world.ctl)
    world.ctl.approve_helper("session")
    settle(world.ctl)
    request = world.ctl.prepared_request()
    assert "recent" in request.sources() and request.section("recent").removable
    world.ctl.approve_remote(request.without("recent"))
    settle(world.ctl)
    assert "When does it come?" not in world.main.calls[-1]["prompt"]


def test_a_session_only_chat_leaves_nothing_for_later(world):
    world.open("Flat", persistence="session_only")
    world.helper.found = {"observations": observe(seen("I agreed with the landlord on a new boiler.", "Flat"))}
    world.ask("I agreed with the landlord on a new boiler.")
    end_session(world.ctl)
    world.open()
    assert "new boiler" not in world.ask("Where were we?")
    assert not any("boil" in w for r in world.ctl.memory_index().records.values() for w in r.words)


def test_the_limits_hold(world):
    for n in range(5):
        world.past(f"I agreed on part {'abcde'[n]} of the plan with the {('mason', 'plumber', 'painter', 'roofer', 'joiner')[n]}.", "Flat",
                   questions=[f"What does the {('mason', 'plumber', 'painter', 'roofer', 'joiner')[n]} cost?"])
    memory = continuity.load(world.ctl.store, world.ids.values())
    assert {n.session for n in memory.notes} == {0, 1, 2} and len(memory.questions) == 3
    limits = continuity.Limits(tokens=60)
    p = continuity.pick("Where were we?", "last", memory, [], list(world.ids.values()), limits=limits)
    assert p.notes and sum(recall.tokens(n.text) + 12 for n in p.notes) + sum(recall.tokens(t) + 4 for _, t in p.questions) <= 60


def test_the_other_strategies_do_not_use_it(world):
    world.past("I agreed with the landlord on a new boiler.", "Flat")
    for strategy in retrieval.STRATEGIES[:3]:
        world.ctl.retrieval = retrieval.Config(strategy=strategy)
        world.open()
        assert "new boiler" not in world.ask("Where were we?")
