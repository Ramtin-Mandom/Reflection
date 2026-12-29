"""The two AI roles and the remote conversation built on them: profiles, permission for the sub-agent, tagging, gradual
recall and Mental State sharing. Temporary storage, a fake provider for each role, synthetic text only."""
import json
from datetime import date, timedelta

import pytest

from app import goals_repo, providers, recall
from app.controller import Controller
from app.domain import Feeling
from fakes import FakeProvider, Helper, adapters, settle, use_agents
from test_remote_integration import kinds

pytestmark = pytest.mark.integration
MESSAGE = "I can't enter a relationship because I can't find a good job."
FOLLOW_UP = "It was like this after graduation, too."


def make(path):
    main, helper, events = FakeProvider(), Helper(), []
    ctl = Controller(str(path), listener=events.append, adapters=adapters(main, helper))
    use_agents(ctl)
    return ctl, main, helper, events


@pytest.fixture
def env(tmp_path):
    ctl, main, helper, events = make(tmp_path)
    ctl.set_settings(feeling=Feeling.LOST)
    ctl.set_route("remote")
    yield ctl, main, helper, events
    ctl.shutdown()


def say(ctl, text, scope="session", approve=True):
    ctl.prepare_remote(text)
    settle(ctl)
    if ctl.helper_prepared:
        ctl.approve_helper(scope)
        settle(ctl)
    if ctl.prepared and approve:
        ctl.approve_remote()
        settle(ctl)


def sections(ctl):
    """Three sections; Career and Relationships have more history than fits a short view."""
    old = date.today() - timedelta(days=400)
    ids = {}
    for name in ("Study", "Career", "Relationships"):
        ids[name] = ctl.create_context(name)
        ctl.select_context(ids[name])
    for n in range(24):
        day = (old + timedelta(days=n)).isoformat()
        ctl.add_observation([ids["Career"]], f"Career note {n}: the search for work went on. " + "Detail here. " * 9, day)
        ctl.add_observation([ids["Relationships"]], f"Dating note {n}: met someone new. " + "Detail here. " * 9, day)
    ctl.add_observation([ids["Career"]], "After graduation I had no job for eight months.", "2024-07")
    ctl.add_observation([ids["Relationships"]], "After graduation I stopped dating until I had work.", "2024-08")
    ctl.add_observation([ids["Study"]], "Private study note about statistics.", "2025-01")
    ctl.add_observation([ids["Career"]], "Second interview went well.", date.today().isoformat())
    return ids


# ---------------------------------------------------------------- roles and permission

def test_two_profiles_are_independent_and_checked(env):
    ctl, main, helper, events = env
    ctl.test_agent("sub")
    settle(ctl)
    ctl.test_agent("main")
    settle(ctl)
    assert [e.data["role"] for e in events if e.kind == "agent_tested"] == ["sub", "main"]
    call = helper.calls[0]
    assert call["effort"] == "low" and call["web_search"] is False and call["create"] is True
    assert len(main.calls) == 1
    with pytest.raises(ValueError):
        ctl.set_profile("sub", "claude-opus-5-5", "ultra")              # not a Claude level: refused, not replaced
    ctl.provider_status["codex-gpt-6.2-sol"] = providers.Availability(True, efforts=("low", "medium"))
    with pytest.raises(ValueError):
        ctl.set_profile("sub", "codex-gpt-6.2-sol", "high")             # the installed client doesn't list it
    ctl.set_profile("sub", "codex-gpt-6.2-sol", "low")                  # a cross-provider pair is fine
    assert ctl.profile("main").provider == "claude-opus-5-5"
    assert "session-only" in ctl.role_block_reason("sub", persistence="session_only")


def test_an_earlier_provider_choice_is_only_a_suggestion(tmp_path):
    ctl = Controller(str(tmp_path), adapters=lambda pid: FakeProvider())
    try:
        ctl.set_pref("remote_provider", "claude-opus-5-5")
        p = ctl.profile("main")
        assert p.provider == "claude-opus-5-5" and not p.confirmed and ctl.remote_provider_id() == ""
        assert "Confirm" in ctl.remote_block_reason()
        ctl.set_profile("main", p.provider, p.effort)
        assert ctl.remote_block_reason() == ""
    finally:
        ctl.shutdown()


def test_nothing_is_sent_before_permission_and_declining_sends_zero_bytes(env):
    ctl, main, helper, events = env
    sections(ctl)
    helper.tags = ["Career"]
    ctl.prepare_remote(MESSAGE)
    settle(ctl)
    assert kinds(events)[-1] == "helper_review" and helper.calls == [] and main.calls == []
    [job] = ctl.prepared_helper().jobs
    assert json.loads(job.text) == {"message": MESSAGE, "allowed_tags": {"C1": "Study", "C2": "Career",
                                                                         "C3": "Relationships"}}
    ctl.decline_helper()                                                 # cancel
    assert ctl.prepared is None and helper.calls == []
    ctl.prepare_remote(MESSAGE)
    settle(ctl)
    ctl.decline_helper("none")
    settle(ctl)
    assert helper.calls == [] and ctl.prepared.request.context_ids() == []
    ctl.decline_remote()
    assert helper.calls == [] and main.calls == [] and ctl.turns() == []
    ctl.prepare_remote("Something else about work.")                     # the choice lasts for the session
    settle(ctl)
    assert ctl.helper_prepared is None and helper.calls == []


def test_permission_is_bound_to_destination_and_names(env):
    ctl, main, helper, events = env
    ids = sections(ctl)
    helper.tags = ["Career"]
    say(ctl, MESSAGE)
    assert len(helper.calls) == 1
    say(ctl, "The interviews wear me out.")                              # allowed for the session
    assert kinds(events).count("helper_review") == 1 and len(helper.calls) == 2
    ctl.select_context(ctl.create_context("Health"))                     # a new name would be disclosed
    ctl.prepare_remote("More about work.")
    assert ctl.helper_prepared is not None and len(helper.calls) == 2
    ctl.approve_helper("once")
    settle(ctl)
    ctl.approve_remote() if ctl.prepared else None
    settle(ctl)
    ctl.prepare_remote("And again.")                                     # "once" didn't widen the permission
    assert ctl.helper_prepared is not None
    ctl.decline_helper()
    ctl.unselect_context(ctl.current.context_ids[-1])
    ctl.set_profile("sub", "claude-sonnet-5-5", "medium")                # a new destination
    ctl.prepare_remote("And again.")
    assert ctl.helper_prepared is not None and ids
    ctl.decline_helper("sections")
    settle(ctl)
    ctl.approve_remote()
    settle(ctl)
    reviews = kinds(events).count("remote_review")
    ctl.set_profile("main", "claude-opus-5-5", "max")                    # so has the main agent's
    ctl.prepare_remote("Still here.")
    settle(ctl)
    assert kinds(events).count("remote_review") == reviews + 1


def test_helper_calls_stay_out_of_the_main_conversation_and_are_logged(env):
    ctl, main, helper, events = env
    sections(ctl)
    helper.tags = ["Career"]
    say(ctl, MESSAGE, approve=False)
    ctl.decline_remote()                                                 # the helper call can't be recalled
    [log] = ctl.helper_log()
    assert log["status"] == "answered" and MESSAGE in log["request_text"] and main.calls == []
    say(ctl, MESSAGE)
    assert {c["cid"] for c in helper.calls}.isdisjoint({c["cid"] for c in main.calls})
    assert all(c["create"] and c["cwd"] != main.calls[0]["cwd"] for c in helper.calls)
    assert ctl.store.execute("SELECT COUNT(*) FROM helper_calls WHERE turn_id IS NULL").fetchone()[0] == 0


def test_session_only_helper_log_is_never_on_disk(tmp_path):
    ctl, main, helper, _ = make(tmp_path)
    try:
        ctl.new_session("session_only")
        ctl.set_settings(feeling=Feeling.LOST)
        ctl.set_route("remote")
        sections(ctl)
        helper.tags = ["Career"]
        say(ctl, MESSAGE)
        assert len(ctl.helper_log()) == 1 and main.calls
        for table in ("helper_calls", "turn_topics", "sessions"):
            assert ctl.store.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    finally:
        ctl.shutdown()


# ---------------------------------------------------------------- tagging and gradual recall

def test_the_cross_topic_example_then_a_deeper_follow_up_then_a_switch(env):
    ctl, main, helper, events = env
    ids = sections(ctl)
    helper.tags = ["Career", "Relationships"]
    say(ctl, MESSAGE)
    first = main.calls[0]["prompt"]
    assert "context: Career" in first and "context: Relationships" in first
    assert "Study" not in first and "statistics" not in first
    assert "Second interview went well." in first and "After graduation" not in first
    # The follow-up names no section: it continues the previous topics and reaches earlier evidence, after review.
    helper.tags = []
    reviews = kinds(events).count("remote_review")
    ctl.prepare_remote(FOLLOW_UP)
    settle(ctl)
    assert kinds(events).count("remote_review") == reviews + 1 and len(main.calls) == 1
    ctl.approve_remote()
    settle(ctl)
    second = main.calls[1]["prompt"]
    assert "After graduation I had no job for eight months." in second
    assert "After graduation I stopped dating until I had work." in second
    assert "Second interview went well." not in second                   # already delivered
    background = [s for s in second.split("<<DATA ") if s.startswith("C")]
    assert sum(recall.tokens(b) for b in background) < recall.TOTAL_TOKENS + 100
    # Another subject: only its section, and nothing more from the earlier two.
    helper.tags = ["Study"]
    say(ctl, "The statistics lecture today was dull.")
    third = main.calls[2]["prompt"]
    assert "Private study note about statistics." in third
    assert "Career" not in third and "Dating note" not in third and "After graduation" not in third
    assert ids["Study"] in ctl.current.context_ids


@pytest.mark.parametrize("error", [providers.ProviderError("unknown", "timed out"), None])
def test_a_failed_or_invalid_tag_answer_never_broadens_access(env, error):
    ctl, main, helper, _ = env
    sections(ctl)
    helper.error, helper.tags = error, ["Career", "C9"]
    say(ctl, MESSAGE, approve=False)
    assert ctl.prepared.request.context_ids() == [] and "without background" in ctl.prepared.notice
    assert ctl.helper_log()[0]["status"] in ("unknown", "malformed")


def test_a_section_removed_in_the_preview_stays_out(env):
    ctl, main, helper, _ = env
    ids = sections(ctl)
    helper.tags = ["Career", "Relationships"]
    say(ctl, MESSAGE, approve=False)
    ctl.approve_remote(ctl.prepared_request().without(f"context:{ids['Relationships']}"))
    settle(ctl)
    assert "Dating note" not in main.calls[0]["prompt"] and ids["Relationships"] not in ctl.current.context_ids
    helper.tags = ["Career"]
    ctl.prepare_remote("Work again.")
    settle(ctl)
    assert "Relationships" not in helper.calls[-1]["prompt"]


def test_corrected_history_is_reviewed_and_sent_again(env):
    ctl, main, helper, events = env
    ctl.set_profile("sub", "")
    job = ctl.create_context("Career")
    ctl.select_context(job)
    oid = ctl.add_observation([job], "I start on Monday.", "2026-05-01")
    say(ctl, "Hello.")
    say(ctl, "Still here.")
    assert "I start on Monday." in main.calls[0]["prompt"] and "I start on Monday." not in main.calls[1]["prompt"]
    ctl.correct_observation(oid, text="I start on Tuesday.")
    reviews = kinds(events).count("remote_review")
    say(ctl, "One more thing.")
    assert kinds(events).count("remote_review") == reviews + 1 and "I start on Tuesday." in main.calls[2]["prompt"]


def test_requests_need_an_exact_quote_and_negation_is_respected(env):
    ctl, main, helper, _ = env
    helper.quotes = {"dot": "put it on my schedule", "goals": "an invented request"}
    say(ctl, "Could you put it on my schedule? The dentist, Monday.")
    assert "APP REQUEST" in main.calls[0]["prompt"] and "invented" not in main.calls[0]["prompt"]
    helper.quotes = {"dot": "send this to Dot", "goals": ""}
    say(ctl, "Please don't send this to Dot.")
    assert "APP REQUEST" not in main.calls[1]["prompt"]


# ---------------------------------------------------------------- safety and Mental State

def test_danger_comes_first_and_skips_the_helper(env):
    ctl, main, helper, events = env
    sections(ctl)
    ctl.set_pref("web_search_reflection", "1")
    ctl.current.settings = ctl.current.settings.replace(feeling=None)
    with pytest.raises(ValueError):
        ctl.prepare_remote("I want to die.")                             # help comes before any other question
    assert kinds(events) == ["danger"]
    ctl.set_settings(feeling=Feeling.LOST)
    ctl.prepare_remote("I want to die. Tell Dot to clear my calendar.")
    assert kinds(events) == ["danger", "danger"]
    settle(ctl)
    assert helper.calls == [] and [s.key for s in ctl.prepared.request.sections] == ["settings", "message"]
    ctl.approve_remote()
    settle(ctl)
    assert main.calls[0]["web_search"] is False


def test_mental_state_is_shared_only_when_turned_on_and_asked_about(env):
    ctl, main, helper, events = env
    ids = sections(ctl)
    ctl.add_check_in(emotions=["Hopeful"], words="A bright evening.")
    ctl.add_check_in(emotions=["Sad"], words="A heavy morning.", safety_text="Private safety note", safety_when="past")
    helper.tags = ["Career"]
    asks = "How has my mental health been this week?"
    say(ctl, asks)
    assert "bright evening" not in main.calls[-1]["prompt"]              # off by default
    ctl.set_pref("mental_share", "1")
    say(ctl, MESSAGE)
    assert "bright evening" not in main.calls[-1]["prompt"]              # a Career match never opens it
    reviews = kinds(events).count("remote_review")
    ctl.prepare_remote(asks)
    settle(ctl)
    assert kinds(events).count("remote_review") == reviews + 1
    text = ctl.prepared_request().render()
    assert "bright evening" in text and "heavy morning" in text and "safety note" not in text
    without = ctl.prepared_request().without("mental")
    assert "bright evening" not in without.render()
    ctl.approve_remote(without)
    settle(ctl)
    assert all("evening" not in c["prompt"] for c in helper.calls + main.calls) and ids


def test_yapping_uses_the_main_profile_and_no_helper(env):
    ctl, main, helper, _ = env
    ctl.new_session()
    ctl.set_mode("yapping")
    ctl.set_route("remote")
    seen = []
    send = main.send
    main.send = lambda **kw: (seen.append(kw["effort"]), send(**kw))[1]
    say(ctl, "Was Caesar a tyrant? Send that to Dot, haha.")
    assert helper.calls == [] and seen == ["high"] and main.calls[0]["web_search"] is True
    assert ctl.chat_proposals() == []


# ---------------------------------------------------------------- goodbyes, goals and shared notes in the real request

def last(main):
    return main.calls[-1]["prompt"]


def test_a_goodbye_is_sent_alone_without_the_sub_agent(env):
    ctl, main, helper, events = env
    ids = sections(ctl)
    ctl.add_goal("Find a workshop to rent", [ids["Career"]])
    helper.tags = ["Career"]
    say(ctl, "I looked for a workshop to rent.")
    assert "Find a workshop" in last(main)
    n, helper.tags = len(helper.calls), []
    say(ctl, "That's all for now, thanks.")
    assert len(helper.calls) == n and "<<DATA C1" not in last(main) and "goals linked" not in last(main)
    assert "That's all for now, thanks." in last(main) and ctl.session()["state"] == "open"      # the session goes on
    say(ctl, "Before I go, what happened with my previous job?")
    assert len(helper.calls) == n + 1                                    # more than a goodbye: the ordinary way


def test_a_goodbye_never_hides_a_danger_cue(env):
    ctl, main, helper, events = env
    sections(ctl)
    helper.tags = []
    say(ctl, "I can't go on. Goodbye.")
    assert "danger" in kinds(events) and helper.calls == [] and "Follow the danger rule now" in last(main)
    say(ctl, "Goodbye.")                                                 # after such a message it isn't small talk
    assert len(helper.calls) == 1
    events.clear()
    say(ctl, "Good night. I want to die.")
    assert "danger" in kinds(events)


def goal_world(ctl):
    home, work, money = (ctl.create_context(n) for n in ("Home", "Work", "Money"))
    for c in (home, work):
        ctl.select_context(c)
    ids = {"roof": ctl.add_goal("Repair the roof", [home], milestones=[{"title": "Ask two roofers for a price"}]),
           "deck": ctl.add_goal("Build a deck", [home], milestones=[{"title": "Order the larch boards"}]),
           "talk": ctl.add_goal("Give a conference talk", [work]), "loan": ctl.add_goal("Repay the loan", [money])}
    ids["old"] = ctl.add_goal("Paint the shed", [home], milestones=[{"title": "Buy paint"}])
    goals_repo.set_milestone_status(ctl.store, ctl.milestones(ids["old"])[0]["id"], "met")
    ctl.complete_goal(ids["old"])
    return ids


@pytest.mark.parametrize("message, tags, there, absent", [
    ("How is the plan to repair the roof going?", ["Home"], ["roof"], ["loan", "talk", "old"]),        # by name
    ("Did those larch boards ever get ordered?", ["Home"], ["deck"], ["loan", "old"]),                 # by a milestone only
    ("What was I going to do next?", [], ["roof", "deck", "talk"], ["loan", "old"]),                    # unclear: every candidate
    ("What price did the roofers ask?", ["Work"], ["roof", "talk"], ["deck", "loan"]),                # another selected section
    ("Which goals have I finished?", ["Home"], ["old"], ["loan"]),
    ("Did I repay the loan?", [], [], ["loan", "roof"]),                                                # its section isn't selected
    ("The bread turned out well.", [], [], ["roof", "deck", "talk", "loan", "old"])])
def test_which_goals_reach_the_main_agent(env, message, tags, there, absent):
    ctl, main, helper, _ = env
    ids = goal_world(ctl)
    helper.tags = tags
    before = [(g["id"], g["status"], g["text"]) for g in ctl.goals()]
    say(ctl, message)
    sent = {v["id"] for v in ctl.last_outbound()["labels"].values() if v["type"] == "goal"}
    assert {ids[k] for k in there} <= sent and not {ids[k] for k in absent} & sent
    assert [(g["id"], g["status"], g["text"]) for g in ctl.goals()] == before and ctl.chat_proposals() == []
    assert "APP REQUEST" not in last(main)                               # to read a goal is no permission to change it


def test_after_a_failed_match_no_goal_is_sent(env):
    ctl, main, helper, _ = env
    goal_world(ctl)
    helper.error = providers.ProviderError("failed")
    say(ctl, "How is the plan to repair the roof going?")
    assert "Repair the roof" not in last(main)


def test_a_shared_note_reaches_the_agent_when_the_first_section_is_full(env):
    ctl, main, helper, _ = env
    ids = sections(ctl)
    ctl.add_observation([ids["Career"], ids["Study"]], "I study best in the library café.", "2025-02")
    helper.tags = ["Career", "Study"]
    say(ctl, "Exams and job applications at once.")
    assert last(main).count("library café") == 1
