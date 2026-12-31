"""Life experiments in a conversation: invitations and their limits, the decision an answer may carry, one approved text in the next message, and
the way back from a page. Temporary storage, a fake provider for each role, synthetic text only."""
import json
from datetime import timedelta

import pytest

from app import clock, db, router, workflows
from app import experiment_repo as repo
from app.domain import Feeling
from app.personal_repo import Conflict
from fakes import settle
from test_automatic import env, ids  # noqa: F401 - the fixture
from test_experiments import finished, start
from test_pattern_flow import FITS, in_chats, notes, prepared

pytestmark = pytest.mark.integration
IDEA = {"action": "life_experiment.draft", "question": "Does my mood change after I start?", "activity": "Open the editor for five minutes", "why": "You said you wait to feel ready.", "prediction": "", "effort": "five minutes"}


def reply(text="That sounds tiring.", **workflow):
    return {"answer": text, "dot": "", "proposals": [], "workflow": {"action": "", "question": "", "activity": "", "why": "", "prediction": "", "effort": "", **workflow}}


def say(ctl, text, main=None, answer=None):
    if answer:
        main.replies.append(answer)
    if prepared(ctl, text):
        ctl.approve_remote()
        settle(ctl)
    return [o for o in ctl.experiment_cards() if o["state"] == "shown"]


def fresh(ctl):
    ctl.new_session()
    ctl.set_settings(feeling=Feeling.LOST)
    ctl.set_route("remote")


def ready(ctl, helper, main):
    """A reviewed pattern with something to try, allowed in chats, and invitations turned on."""
    notes(ctl)
    pid = in_chats(ctl, helper)
    ctl.add_try(pid, ctl.pattern(pid)["current_rev"], "Try the smallest version before adding a feature", "I will miss the features")
    ctl.decide_pattern(pid, "agree")
    ctl.use_pattern_in_chats(pid)
    ctl.set_pref("experiment_offers", "1")
    main.replies += [reply("That sounds tiring.") for _ in range(8)]
    return pid


def later(monkeypatch, days):
    now = clock.now() + timedelta(days=days)
    monkeypatch.setattr(clock, "_source", lambda: now)


def complete(ctl, n):
    for _ in range(n):
        sid = db.new_id()
        with ctl.store:
            ctl.store.execute("INSERT INTO sessions(id, title, persistence, mode, state, depth, created_utc, updated_utc) VALUES(?,?,'saved','formal','reviewed','balanced',?,?)", (sid, sid, db.utc_now(), db.utc_now()))
            ctl.store.execute("INSERT INTO session_commits(id, session_id, revision, summary, record_json, created_utc) VALUES(?,?,1,'','{}',?)", (sid, sid, db.utc_now()))


# ---------------------------------------------------------------- invitations

def test_nothing_comes_up_until_it_is_turned_on(env):  # noqa: F811
    ctl, main, helper, _ = env
    ready(ctl, helper, main)
    ctl.set_pref("experiment_offers", "0")
    assert say(ctl, FITS) == []


@pytest.mark.parametrize("text", [FITS + " I just want you to listen.", FITS + " Please no advice.", "The weather is nice."])
def test_it_stays_quiet_when_the_user_wants_to_be_heard(env, text):  # noqa: F811
    ctl, main, helper, _ = env
    ready(ctl, helper, main)
    assert say(ctl, text) == [] and not repo.displays(ctl.store)


def test_one_invitation_then_both_limits_and_a_refusal_that_lasts(env, monkeypatch):  # noqa: F811
    ctl, main, helper, _ = env
    pid = ready(ctl, helper, main)
    [card] = say(ctl, FITS)
    assert card["automatic"] and card["source"] == f"pattern:{pid}" and "4 occasions" in card["payload"]["why"]
    assert say(ctl, FITS) == [card] and len(repo.displays(ctl.store)) == 1
    assert not ctl.store.execute("SELECT 1 FROM chat_proposals").fetchone()          # the phone lists those
    ctl.decide_offer(card["id"], "rejected")
    assert repo.offer(ctl.store, card["id"])["payload"] == {}
    complete(ctl, 3)
    fresh(ctl)
    assert say(ctl, FITS) == []                                                      # three sessions, but the same day
    later(monkeypatch, 61)
    fresh(ctl)
    assert say(ctl, FITS) == [] and len(repo.displays(ctl.store)) == 1               # and after 60 days nothing new happened


def test_of_two_at_once_one_wins(env):  # noqa: F811
    ctl, main, helper, _ = env
    ready(ctl, helper, main)
    [card] = say(ctl, FITS)
    with pytest.raises(Exception):
        with ctl.store:
            repo.count_display(ctl.store, card["id"], "second_take", "other")
    a, b = ctl.accept_offer(card["id"]), ctl.accept_offer(card["id"])
    assert a == b and len(ctl.experiments()) == 1
    x = ctl.experiment(a)
    assert (x["state"], x["progress"]["recorded"], x["origin"]) == ("active", 0, "pattern") and x["sources"][0]["name"]
    ctl.delete_pattern(card["source_id"])
    assert ctl.experiment(a)["sources"][0]["name"] == "a deleted pattern"


def test_a_changed_pattern_closes_its_card(env):  # noqa: F811
    ctl, main, helper, _ = env
    pid = ready(ctl, helper, main)
    [card] = say(ctl, FITS)
    ctl.change_pattern(pid, ctl.pattern(pid)["current_rev"], title="Another name")
    assert ctl.suggested_experiments() == []
    with pytest.raises(Conflict):
        ctl.accept_offer(card["id"])
    assert ctl.experiments() == []


# ---------------------------------------------------------------- the decision of an answer

def test_the_old_format_is_used_until_the_switch_is_on(env):  # noqa: F811
    ctl, main, _, _ = env
    say(ctl, "I want to try something small.", main, reply(**IDEA))
    assert main.calls[-1]["schema"] is router.OUTPUT_SCHEMA and "workflow" not in main.calls[-1]["system"] and ctl.experiment_cards() == []
    ctl.set_pref("workflow_replies", "1")
    [card] = say(ctl, "I want to try something small.", main, reply(**IDEA))
    assert main.calls[-1]["schema"] is workflows.SCHEMA and not card["automatic"] and card["payload"]["plan"]["activity"] == IDEA["activity"]
    assert router.OUTPUT_SCHEMA["required"] == ["answer", "dot", "proposals"] and ctl.experiments() == []


@pytest.mark.parametrize("bad", [{"action": "life_experiment.accept"}, {"action": "life_experiment.draft", "target": "x"}, {"activity": "Skip meals for two days"}, {"question": ""}])
def test_a_decision_that_cannot_be_used_leaves_the_answer_alone(env, bad):  # noqa: F811
    ctl, main, _, _ = env
    ctl.set_pref("workflow_replies", "1")
    assert say(ctl, "I want to try something small.", main, reply("Here is my answer.", **{**IDEA, **bad})) == []
    assert ctl.turns()[-1]["text"] == "Here is my answer." and len(main.calls) == 1


def test_what_the_user_did_not_ask_for_falls_under_the_limits(env):  # noqa: F811
    ctl, main, _, _ = env
    ctl.set_pref("workflow_replies", "1")
    assert say(ctl, "I keep waiting to feel ready.", main, reply(**IDEA)) == []


@pytest.mark.parametrize("text, answered, done", [("Yes, let's do it", "It is up to you.", "yes"), ("Yes, but later", "It is up to you.", None), ("“Yes”", "It is up to you.", None),
                                                  ("yes", "Do you mean today?", None), ("No thanks", "It is up to you.", "no")])
def test_only_a_clear_answer_to_the_one_open_card_counts(env, text, answered, done):  # noqa: F811
    ctl, main, _, _ = env
    ctl.set_pref("workflow_replies", "1")
    say(ctl, "I want to try something small.", main, reply(answered, **IDEA))
    got = ctl.take_offer_answer(text)
    assert (got or {}).get("answer") == done and len(ctl.experiments()) == (done == "yes")
    assert ctl.take_offer_answer(text) is None


def test_a_session_only_card_makes_a_session_only_experiment(env):  # noqa: F811
    ctl, main, _, _ = env
    ctl.set_persistence("session_only")
    ctl.set_pref("workflow_replies", "1")
    [card] = say(ctl, "I want to try something small.", main, reply(**IDEA))
    eid = ctl.accept_offer(card["id"])
    assert ctl.experiment(eid)["temporary"] and not any(ctl.store.execute(f"SELECT 1 FROM {t}").fetchone() for t in ("experiments", "experiment_offers", "experiment_sources"))
    ctl.delete_session(ctl.current.id)
    assert ctl.experiment(eid)["state"] == "active"


# ---------------------------------------------------------------- one approved text in the next message

ABOUT = "I can't get started on the familiar task, how do I open the editor?"


def allowed(ctl, text="Opening a familiar task for five minutes helped me start when I knew the first step."):
    career, health = ids(ctl)["Career"], next(i for n, i in ids(ctl).items() if n != "Career")
    eid, attempts = finished(ctl)
    ctl.set_experiment_contexts(eid, [health], attempts[0])
    did = ctl.keep_discovery({"text": text}, [(eid, "", "support")])
    ctl.use_in_chats("discovery", did, ctl.excerpt_text("discovery", did), [career])
    ctl.set_pref("experiment_chat", "1")
    return eid, attempts, did, health


def test_the_text_is_shown_can_be_taken_out_and_is_checked_before_sending(env):  # noqa: F811
    ctl, main, helper, _ = env
    helper.picks = ["Career"]
    eid, attempts, did, _ = allowed(ctl)
    p = prepared(ctl, ABOUT)
    [use] = p.request.keys("experiment")
    assert p.needs_review and "Opening a familiar task" in p.request.render() and ctl.experiment_of_use(use) == eid and "40 minutes" not in p.request.render()
    ctl.delete_attempt(attempts[0])
    assert ctl.approve_remote() == {"rebuilt": True} and ctl.prepared.request.keys("experiment") == [] and not main.calls
    ctl.change_discovery(did, 1, links=[(eid, "", "support")])
    ctl.use_in_chats("discovery", did, ctl.excerpt_text("discovery", did), [ids(ctl)["Career"]])
    p = prepared(ctl, ABOUT)
    ctl.approve_remote(p.request.without("experiment:" + p.request.keys("experiment")[0]))
    settle(ctl)
    assert "Opening a familiar task" not in main.calls[-1]["prompt"]
    assert prepared(ctl, ABOUT) is None or ctl.prepared.request.keys("experiment") == []


def test_a_closed_section_of_one_occasion_holds_the_whole_text_back(env):  # noqa: F811
    ctl, _, helper, _ = env
    helper.picks = ["Career"]
    *_, health = allowed(ctl)
    p = prepared(ctl, ABOUT)
    assert p.request.keys("experiment")
    ctl.decline_remote()
    ctl.exclude_here(health)
    p = prepared(ctl, ABOUT)
    assert p.request.keys("experiment") == [] and "familiar task for five" not in p.request.render()


def test_reopening_and_unrelated_messages_bring_nothing(env):  # noqa: F811
    ctl, _, helper, _ = env
    helper.picks = ["Career"]
    eid, *_ = allowed(ctl)
    assert prepared(ctl, "My colleague moved to Porto.").request.keys("experiment") == []
    ctl.reopen_experiment(eid)
    assert prepared(ctl, ABOUT).request.keys("experiment") == []


# ---------------------------------------------------------------- the way back

def test_a_result_goes_once_to_the_chat_it_was_for(env):  # noqa: F811
    ctl, main, helper, _ = env
    helper.picks = ["Career"]
    notes(ctl)
    career = ids(ctl)["Career"]
    pid = ctl.add_pattern("Planning first", "Long planning can delay the start", [career], [ctl.pattern_notes()[0]["id"]])
    checks = {"pattern": pid, "rev": 1}
    ctl.write_journal("Hello.")
    origin = ctl.current.id
    ctl.begin_visit("patterns")
    ctl.begin_visit("experiments")
    assert ctl.end_visit().page == "patterns" and ctl.end_visit("Planning first", "Long planning can delay the start", checks) is None
    fresh(ctl)
    assert ctl.results_here() == [] and not prepared(ctl, "My job is hard.").request.keys("result")
    ctl.open_session(origin)
    ctl.set_settings(feeling=Feeling.LOST)
    ctl.set_route("remote")
    p = prepared(ctl, "My job is hard.")
    assert p.needs_review and "Long planning can delay" in p.request.render()
    ctl.approve_remote()
    settle(ctl)
    assert "Long planning can delay" in main.calls[-1]["prompt"] and ctl.results_here() == []
    ctl.begin_visit("patterns")
    ctl.end_visit("Planning first", "Long planning can delay the start", checks)
    ctl.change_pattern(pid, 1, title="Another")
    assert ctl.results_here() == []
    ctl.begin_visit("patterns")
    ctl.delete_session(origin)
    ctl.end_visit("Planning first", "text", {})
    assert ctl.visit_results == []


def test_a_deleted_chat_leaves_the_notebook_and_ends_what_rested_on_it(env):  # noqa: F811
    ctl = env[0]
    eid = start(ctl)
    tid = ctl.write_journal("I started and it was easy.")
    aid = ctl.attach_to_experiment(eid, ctl.current.id, tid, "I started and it was easy.", "attempt")
    ctl.finish_experiment(eid)
    did = ctl.keep_discovery({"text": "Starting is easy."}, [(eid, aid, "support")])
    ctl.use_in_chats("discovery", did, "Starting is easy.", [ids(ctl)["Career"]])
    ctl.delete_session(ctl.current.id)
    x = ctl.experiment(eid)
    assert x["attempts"][0]["outcome"] == "I started and it was easy." and not x["attempts"][0]["sources"]
    assert repo.use_of(ctl.store, "discovery", did)["status"] == "stale"


def test_the_saved_request_keeps_its_format_for_a_retry(env):  # noqa: F811
    ctl, main, _, _ = env
    ctl.set_pref("workflow_replies", "1")
    main.replies.append(Exception("boom"))
    prepared(ctl, "I want to try something small.")
    ctl.approve_remote()
    settle(ctl)
    ctl.set_pref("workflow_replies", "0")
    main.replies.append(reply(**IDEA))
    turn = ctl.turns()[-1]
    assert json.loads(turn["outbound_text"])["app"]["workflow"] == 1
    ctl.retry(turn["id"])
    settle(ctl)
    assert main.calls[-1]["schema"] is workflows.SCHEMA and len(ctl.experiment_cards()) == 1
