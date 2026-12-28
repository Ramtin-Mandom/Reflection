"""Requests in a chat to change goals, milestones and contexts, through the controller: fixed rules find them, the main
agent answers in the router's format, and the app turns the proposals into cards. Temporary storage and a fake
provider; synthetic text only."""
import pytest

from app import providers, router
from app.controller import Controller
from app.domain import Feeling
from fakes import FakeProvider, say, settle, use_agents

pytestmark = pytest.mark.integration


@pytest.fixture
def env(tmp_path):
    main = FakeProvider()
    ctl = Controller(str(tmp_path), adapters=lambda pid: main)
    use_agents(ctl, sub=False)
    study = ctl.create_context("Study", "Second year.")
    exam = ctl.add_goal("Pass the statistics exam", [study],
                        milestones=[{"title": "Book the exam", "criteria": "Confirmation email"},
                                    {"title": "Do a mock test"}])
    run = ctl.add_goal("Run a 5k", [study], milestones=[{"title": "Buy running shoes"}])
    read = ctl.add_goal("Read more novels", [study])
    ctl.select_context(study)
    ctl.set_settings(feeling=Feeling.READY)
    yield ctl, main, {"study": study, "exam": exam, "run": run, "read": read}
    ctl.shutdown()


def blank(**kw):
    base = {"kind": "", "target": "", "change": "", "text": "", "replaces": "", "title": "", "outcome": "",
            "contexts": [], "milestones": [], "remove": [], "status": "", "note_kind": "", "reason": "Asked"}
    return base | kw


def answer(text="Okay.", dot="", proposals=()):
    return {"answer": text, "dot": dot, "proposals": list(proposals)}


def cards(ctl):
    return ctl.chat_proposals()


def test_plain_talk_asks_for_nothing_extra(env):
    ctl, main, _ = env
    say(ctl, "I feel a bit flat today.")
    assert "APP REQUEST" not in main.calls[0]["prompt"] and cards(ctl) == []


def test_a_routed_answer_is_split_into_the_reply_and_cards(env):
    ctl, main, ids = env
    main.replies = [answer("Well done on booking it.", proposals=[blank(kind="milestone_status", target="M1",
                                                                         status="met")])]
    say(ctl, "I booked the exam this morning!")
    sent = main.calls[0]
    # the fixed rules leave a "done" report to the agent, which may suggest the milestone on its own
    assert "APP REQUEST" not in sent["prompt"] and "M1 [open] Book the exam" in sent["prompt"]
    assert sent["schema"] is router.OUTPUT_SCHEMA
    assert ctl.turns()[-1]["text"] == "Well done on booking it."           # only the answer is the reply
    [card] = cards(ctl)
    assert card["kind"] == "milestone_status" and card["turn_id"] == ctl.turns()[-1]["id"]
    ctl.accept_proposal(card["id"])
    assert ctl.goal_progress(ids["exam"])["label"] == "1 of 2 milestones met"


def test_goal_actions_the_user_asked_for(env):
    ctl, main, ids = env
    main.replies = [answer(proposals=[blank(kind="goal_delete", target="G3")]),
                     answer(proposals=[blank(kind="goal_status", target="G2", status="paused")]),
                     answer(proposals=[blank(kind="goal_update", target="G2", title="Run a 10k",
                                             milestones=[{"target": "", "title": "Run 8k", "criteria": "Logged once"}])])]
    say(ctl, "Please delete my reading goal.")
    [card] = cards(ctl)
    assert card["kind"] == "goal_delete" and "Deletes the goal" in ctl.describe_proposal(card)["detail"]
    ctl.accept_proposal(card["id"])
    assert ctl.goal(ids["read"]) is None
    say(ctl, "Pause the running goal for a while.")
    ctl.accept_proposal(cards(ctl)[0]["id"])
    assert ctl.goal(ids["run"])["status"] == "paused"
    say(ctl, "Change my running goal to a 10k.")
    [card] = cards(ctl)
    assert ctl.describe_proposal(card)["detail"].splitlines() == [
        "Title: Run a 5k → Run a 10k", "Add milestone: Run 8k (done when: Logged once)"]
    ctl.accept_proposal(card["id"])
    assert ctl.goal(ids["run"])["text"] == "Run a 10k"


def test_an_answer_without_the_change_gets_a_notice(env):
    ctl, main, _ = env
    main.replies = [answer("Tell me more about that goal.")]
    say(ctl, "I want to change a goal.")
    [notice] = cards(ctl)
    assert notice["kind"] == "notice" and "didn't include the change" in notice["payload"]["text"]
    ctl.acknowledge(notice["id"])
    assert cards(ctl) == []


@pytest.mark.parametrize("bad", ["Sure, I paused it.", {"dot": "", "proposals": []}, ["x"]])
def test_an_answer_in_the_wrong_format_changes_nothing(env, bad):
    ctl, main, ids = env
    main.replies = [bad]
    say(ctl, "Pause my running goal.")
    [turn] = ctl.turns()
    assert turn["delivery"] == "unanswered" and cards(ctl) == [] and ctl.goal(ids["run"])["status"] == "active"


def test_a_failed_reply_is_asked_again_on_retry(env):
    ctl, main, _ = env
    main.replies = [providers.ProviderError("unknown", "timed out"),
                    answer(proposals=[blank(kind="goal_status", target="G2", status="paused")])]
    say(ctl, "Pause my running goal.")
    user = ctl.turns()[-1]
    assert user["role"] == "user" and user["delivery"] == "unanswered" and cards(ctl) == []
    ctl.retry(user["id"])
    settle(ctl)
    assert [t["role"] for t in ctl.turns()] == ["user", "assistant"]
    assert [c["kind"] for c in cards(ctl)] == ["goal_status"]             # made once, with the answer
    assert main.calls[0]["prompt"] == main.calls[1]["prompt"]


def test_end_session_closes_open_cards_without_applying_them(env):
    ctl, main, ids = env
    main.replies = [answer(), answer(proposals=[blank(kind="goal_update", target="G2", title="Run a 10k")])]
    say(ctl, "pause a goal")
    say(ctl, "change my running goal to a 10k")
    ctl.end_session()
    ctl.close_without_summary(ctl.current.id)
    # the notice is just closed; the unconfirmed change is listed, not applied
    assert ctl.last_commit()["record"]["unconfirmed"] == ["goal_update"]
    assert ctl.chat_proposals() == [] and ctl.goal(ids["run"])["text"] == "Run a 5k"
