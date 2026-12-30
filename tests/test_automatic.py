"""Letting the app find the sections, through the controller: consent, exclusions, follow-ups and the check before sending.
Temporary storage, a fake provider for each role, synthetic text only."""
import json

import pytest

from app import entity_repo, selector
from app.controller import Controller
from app.domain import Depth, Feeling
from fakes import FakeProvider, Helper, adapters, settle, use_agents

pytestmark = pytest.mark.integration
LOAN = "Tom the chemistry teacher lent me his projector until the holidays."


def make(path):
    main, helper, events = FakeProvider(), Helper(), []
    ctl = Controller(str(path), listener=events.append, adapters=adapters(main, helper))
    use_agents(ctl)
    ctl.set_up_tree()
    ctl.set_settings(feeling=Feeling.LOST)
    ctl.set_route("remote")
    return ctl, main, helper, events


@pytest.fixture
def env(tmp_path):
    ctl, main, helper, events = make(tmp_path)
    yield ctl, main, helper, events
    ctl.shutdown()


def ids(ctl):
    return {n.name: n.id for n in ctl.tree().values()}


def ask(ctl, text, approve=True, scope="session"):
    """One message. Returns the names of the sections in the request."""
    ctl.prepare_remote(text)
    settle(ctl)
    if ctl.helper_prepared:
        ctl.approve_helper(scope)
        settle(ctl)
    if ctl.prepared is None:                                              # everything in it was approved before
        names = [t["outbound_text"] for t in ctl.turns() if t["role"] == "user"][-1]
        return [n for n in ids(ctl) if f"context: {n}>>" in json.loads(names)["request"]]
    names = [ctl.context(i)["name"] for i in ctl.prepared.request.context_ids()]
    if approve:
        ctl.approve_remote()
        settle(ctl)
    return names


def filled(ctl):
    at = ids(ctl)
    teaching = ctl.add_child_context(at["Career"], "Teaching", "The school and its people")
    ctl.add_observation([teaching], LOAN, "2026-11-20")
    ctl.add_observation([at["Relationships"]], "Tom, my partner, wants quiet evenings.", "2026-11-22")
    for n in range(8):
        ctl.add_observation([at["Health & Wellbeing"]], f"Walk number {n} by the river.", f"2026-10-0{n + 1}")
    return {**at, "Teaching": teaching}


def test_a_new_profile_starts_automatic_and_asks_before_the_sub_agent_sees_anything(env):
    ctl, main, helper, events = env
    filled(ctl)
    ctl.place_context(ids(ctl)["Family"], None, description="A private word: zebra", use="excluded")
    assert ctl.helper_mode() == "directory"
    ctl.prepare_remote("I keep comparing myself with everyone at work.")
    settle(ctl)
    review = ctl.prepared_helper()
    assert helper.calls == [] and main.calls == [] and [j.purpose for j in review.jobs] == ["selecting"]
    menu = json.loads(review.jobs[0].text)["menu"]
    assert "Teaching" in str(menu["under Career"]) and review.later == []        # one request with all of it, so nothing can follow
    ctl.decline_helper()
    ctl.compact_directory = False
    ctl.prepare_remote("I keep comparing myself with everyone at work.")
    review = ctl.prepared_helper()
    shown = json.dumps(menu) + review.jobs[0].text + " ".join(review.later)
    assert "zebra" not in shown and "Family\"" not in shown and LOAN not in shown
    assert any("Teaching" in line for line in review.later)               # what a next request may contain is part of the review
    ctl.decline_helper()
    assert helper.calls == [] and main.calls == []


def test_a_vague_opener_opens_nothing(env):
    ctl, main, helper, _ = env
    filled(ctl)
    assert ask(ctl, "I feel stuck today with everything.") == [] and "context:" not in main.calls[-1]["prompt"]


def test_permission_covers_the_same_cards_and_not_a_changed_one(env):
    ctl, main, helper, events = env
    at = filled(ctl)
    helper.picks = ["Health & Wellbeing"]
    assert ask(ctl, "I slept badly after the late walk.") == ["Health & Wellbeing"]
    ask(ctl, "My neighbours are loud and I can't concentrate.")
    assert [e.kind for e in events].count("helper_review") == 1
    ctl.place_context(at["Teaching"], at["Career"], description="The school, and the quarrel with the head")
    ctl.prepare_remote("The weather keeps me from running outside.")
    assert ctl.helper_prepared is not None                                # a new wording would be disclosed


def test_the_loan_is_found_without_naming_a_section_even_when_the_answer_misses_it(env):
    ctl, main, helper, _ = env
    filled(ctl)
    helper.picks = []
    assert ask(ctl, "Whose projector do I have, and until when?", approve=False) == ["Teaching"]
    text = ctl.prepared.request.render()
    assert "until the holidays" in text and "partner" not in text
    path, reason = next(iter(ctl.prepared.reasons.values()))
    assert path == "Career → Teaching" and reason
    [menu] = helper.menus()
    assert [c["name"] for group in menu["menu"].values() for c in group.values() if c.get("possible_match")] == ["Teaching"]


def test_a_follow_up_stays_without_a_new_call_and_a_new_topic_leaves(env):
    ctl, main, helper, _ = env
    filled(ctl)
    helper.picks = ["Career", "Teaching"]
    assert "Teaching" in ask(ctl, "Whose projector do I have, and until when?")
    calls = len(helper.calls)
    assert ask(ctl, "What happened next?", approve=False) == ["Teaching"] and len(helper.calls) == calls
    assert ctl._earlier_topics(ctl.current.id)[-1] == {ids(ctl)["Teaching"]}
    helper.picks, helper.something_new = ["Health & Wellbeing"], True
    assert ask(ctl, "I would like to walk more often this winter.") == ["Health & Wellbeing"]
    assert len(helper.calls) == calls + 2


def test_a_closed_section_leaves_no_trace_in_the_ranking_or_the_request(env):
    ctl, main, helper, _ = env
    at = filled(ctl)
    [loan] = [o for o in ctl.section_history(at["Teaching"]) if o.text == LOAN]
    ctl.correct_observation(loan.id, context_ids=[at["Teaching"], at["Family"]])
    ctl.place_context(at["Family"], None, use="excluded")
    ctl.prepare_remote("Whose projector do I have, and until when?")
    assert "possible_match" not in ctl.prepared_helper().jobs[0].text     # its second section is still open; the note is not
    helper.picks = ["Career", "Teaching"]
    ctl.approve_helper()
    settle(ctl)
    assert "projector" not in ctl.prepared.request.render().replace("Whose projector do I have, and until when?", "")


def test_a_failed_call_adds_nothing(env):
    ctl, main, helper, _ = env
    filled(ctl)
    helper.error = RuntimeError("boom")
    assert ask(ctl, "Whose projector do I have, and until when?", approve=False) == []
    assert ctl.prepared.notice and "holidays" not in ctl.prepared.request.render()


def test_a_section_that_changed_since_the_preview_is_reviewed_again(env):
    ctl, main, helper, events = env
    at = filled(ctl)
    ask(ctl, "Whose projector do I have, and until when?", approve=False)
    [loan] = [o for o in ctl.section_history(at["Teaching"]) if o.text == LOAN]
    ctl.delete_observation(loan.id)
    assert ctl.approve_remote() == {"rebuilt": True} and main.calls == []
    assert "holidays" not in ctl.prepared.request.render() and [e.kind for e in events][-1] == "remote_review"
    assert "turn_id" in ctl.approve_remote()


def test_removing_a_section_keeps_it_out_for_the_session(env):
    ctl, main, helper, _ = env
    at = filled(ctl)
    helper.picks = ["Career", "Teaching"]
    ask(ctl, "Whose projector do I have, and until when?", approve=False)
    result = ctl.approve_remote(ctl.prepared.request.without(f"context:{at['Teaching']}"))
    settle(ctl)
    assert result["removed"] == [at["Teaching"]] and ctl.excluded_here() == [at["Teaching"]]
    assert ask(ctl, "Until when may I keep the projector?") != ["Teaching"] and "holidays" not in main.calls[-1]["prompt"]


def test_picked_sections_count_and_too_many_need_a_decision(env):
    ctl, main, helper, _ = env
    at = filled(ctl)
    ctl.select_context(at["Teaching"])
    helper.picks = ["Health & Wellbeing", "Family"]
    assert ask(ctl, "How do my walks and work fit together?") == ["Teaching", "Health & Wellbeing"]
    for name in ("Family", "Education"):
        ctl.select_context(at[name])
    with pytest.raises(ValueError, match="one message can use 2"):
        ctl.prepare_remote("And now?")


def test_broader_recall_needs_deep_and_a_yes(env):
    ctl, *_ = env
    with pytest.raises(ValueError):
        ctl.set_broad_recall(True)
    ctl.set_settings(depth=Depth.DEEP)
    assert ctl.recall_budget().contexts == 2                              # the depth alone changes nothing
    ctl.set_broad_recall(True)
    assert ctl.recall_budget().contexts == 4
    ctl.set_settings(depth=Depth.STANDARD)
    assert ctl.recall_budget().contexts == 2


def test_a_session_from_before_keeps_its_way(tmp_path):
    main, helper = FakeProvider(), Helper()
    ctl = Controller(str(tmp_path), adapters=adapters(main, helper))
    try:
        use_agents(ctl)
        study = ctl.create_context("Study", "Second-year courses.")
        ctl.set_draft("Something started earlier")
        assert ctl.set_up_tree() is False and ctl.mapping_open() and ctl.helper_mode() == "auto"
        old = ctl.current.id
        ctl.apply_mapping({study: ("root", "education")})
        assert not ctl.mapping_open() and ctl.helper_mode() == "auto"
        ctl.new_session()
        assert ctl.helper_mode() == "directory"
        ctl.open_session(old)
        assert ctl.helper_mode() == "auto" and ctl.context(study)["body"] == "Second-year courses."
    finally:
        ctl.shutdown()


def two_toms(ctl):
    at = filled(ctl)
    with ctl.store:
        for oid, role in ((o["id"], r) for t, r in ((LOAN, "chemistry teacher"), ("Tom, my partner, wants quiet evenings.", "partner"))
                          for o in ctl.store.execute("SELECT id FROM personal_observations WHERE text = ?", (t,))):
            entity_repo.insert_mention(ctl.store, oid, "Tom", role=role)
    [group] = entity_repo.to_review(ctl.store)
    return at, [entity_repo.assign(ctl.store, [m["id"]], name="Tom")[1] for m in group["mentions"]]


def test_a_role_says_which_tom_and_the_other_ones_notes_stay_out(env):
    ctl, main, helper, _ = env
    at, _ = two_toms(ctl)
    helper.picks = ["Relationships", "Career"]
    ask(ctl, "What did Tom, the chemistry teacher, lend me?", approve=False)
    text = ctl.prepared.request.render()
    assert "projector until the holidays" in text and "quiet evenings" not in text and ctl.prepared.request.section("people") is None


def test_an_unclear_tom_is_said_to_be_unclear(env):
    ctl, main, helper, _ = env
    two_toms(ctl)
    helper.picks = ["Relationships", "Career"]
    ask(ctl, "What did Tom want from me?", approve=False)
    line = ctl.prepared.request.section("people").text
    assert "2 different people" in line and "chemistry teacher" in line and "partner" in line


def test_a_closed_namesake_changes_nothing(env):
    ctl, main, helper, _ = env
    at, _ = two_toms(ctl)
    ctl.place_context(at["Relationships"], None, use="excluded")
    helper.picks = ["Career", "Teaching"]
    ask(ctl, "What did Tom want from me?", approve=False)
    with_him, shown = ctl.prepared.request.sections, helper.menus()
    for o in ctl.section_history(at["Relationships"]):
        ctl.delete_observation(o.id)
    ctl.decline_remote()
    helper.calls.clear()
    ask(ctl, "What did Tom want from me?", approve=False)
    assert ctl.prepared.request.sections[2:] == with_him[2:] and helper.menus() == shown[-len(helper.menus()):]
    assert ctl.prepared.request.section("people") is None


def rowing(ctl):
    """Projects holds nothing itself; what is known lies in its subsections."""
    at = filled(ctl)
    boat = ctl.add_child_context(at["Projects & Aspirations"], "Rowing boat", "The old boat")
    loft = ctl.add_child_context(at["Projects & Aspirations"], "Loft", "The ladder and the floor")
    ctl.add_observation([boat], "I replaced two planks of the hull.", "2026-11-02")
    return {**at, "Rowing boat": boat, "Loft": loft}


def test_the_menu_says_where_there_is_nothing_and_nothing_about_what_is_there(env):
    ctl, main, helper, _ = env
    at = rowing(ctl)
    ctl.prepare_remote("Which wood did I use lately?")
    review = ctl.prepared_helper()
    cards = {c["name"]: c for c in json.loads(review.jobs[0].text)["menu"]["sections"].values()}
    assert cards["Family"]["notes"] == "none yet" and cards["Projects & Aspirations"]["notes"] == "only in its subsections" and "notes" not in cards["Health & Wellbeing"]
    below = {c["name"]: c for c in json.loads(review.jobs[0].text)["menu"]["under Projects & Aspirations"].values()}
    assert below["Loft"]["notes"] == "none yet" and "notes" not in below["Rowing boat"] and "new" not in below["Rowing boat"]["about"]
    ctl.decline_helper()
    # A note that is closed for this chat doesn't count, so the menu doesn't hint at it.
    [note] = ctl.section_history(at["Rowing boat"])
    ctl.correct_observation(note.id, context_ids=[at["Rowing boat"], at["Family"]])
    ctl.place_context(at["Family"], None, use="excluded")
    ctl.new_session()
    ctl.set_settings(feeling=Feeling.LOST)
    ctl.set_route("remote")
    ctl.prepare_remote("Which wood did I use lately?")
    cards = {c["name"]: c for c in json.loads(ctl.prepared_helper().jobs[0].text)["menu"]["sections"].values()}
    assert cards["Projects & Aspirations"]["notes"] == "none yet"


def test_compact_and_staged_menus_reach_the_same_section(env):
    ctl, main, helper, _ = env
    rowing(ctl)
    assert ctl.compact_directory is True                                  # the default; staged is kept for comparisons
    ctl.compact_directory = False
    helper.picks = ["Rowing boat", "Projects & Aspirations"]
    assert "Rowing boat" in ask(ctl, "What did I repair before winter?", approve=False)
    assert len(helper.menus()) == 2 and list(helper.menus()[0]["menu"]) == ["sections"]
    ctl.decline_remote()
    helper.calls.clear()
    ctl.compact_directory = True
    assert ask(ctl, "What did I repair before winter?", approve=False) == ["Rowing boat"]
    assert len(helper.menus()) == 1 and "under Projects & Aspirations" in helper.menus()[0]["menu"]


def test_an_empty_choice_does_not_hide_the_note_that_fits(env):
    ctl, main, helper, _ = env
    rowing(ctl)
    helper.picks = ["Family"]                                             # valid, and there is nothing in it
    assert ask(ctl, "How many planks of the hull are new?", approve=False)[0] == "Rowing boat"
    assert "two planks" in ctl.prepared.request.render()


def test_a_weaker_match_does_not_push_out_a_chosen_section(env):
    ctl, main, helper, _ = env
    at = rowing(ctl)
    ctl.add_observation([at["Emotions"]], "When the coach criticised my stroke I was ashamed.", "2026-11-04")
    ctl.add_observation([at["Rowing boat"]], "The coach criticised the varnish of the hull.", "2026-11-05")
    ctl.add_observation([at["Education"]], "Somebody criticised the seminar.", "2026-11-06")
    helper.picks = ["Rowing boat", "Emotions"]
    ctl.compact_directory = True
    assert ask(ctl, "What happened when the coach criticised my hull?", approve=False) == ["Rowing boat", "Emotions"]


def test_equal_matches_come_in_the_order_they_were_recorded(tmp_path):
    seen = []
    for n in range(4):                                                    # the IDs are random, so four profiles would differ
        ctl, *_ = make(tmp_path / str(n))
        try:
            at = ids(ctl)
            for word in ("Family", "Education", "Career"):
                ctl.add_observation([at[word]], f"The harbour from my {word.lower()} side.", "2026-11-02")
            for k in range(12):
                ctl.add_observation([at["Health & Wellbeing"]], f"Walk number {k} by the river.", "2026-10-02")
            elig = ctl.eligible()
            found = ctl.memory_index().search("When was I at the harbour?", elig.allowed)
            seen.append([ctl.tree()[s.contexts[0]].name for s in ctl._strong("When was I at the harbour?", elig, found)])
        finally:
            ctl.shutdown()
    assert seen == [["Family", "Education", "Career"]] * 4


@pytest.mark.parametrize("deep", [False, True])
def test_one_request_is_enough_at_both_depths(env, deep):
    ctl, main, helper, _ = env
    rowing(ctl)
    ctl.budgets = {k: ctl.budgets["deep" if deep else "normal"] for k in ctl.budgets}
    assert ctl.recall_budget() is (selector.DEEP if deep else selector.NORMAL)
    helper.picks = ["Rowing boat"]
    assert ask(ctl, "What did I repair before winter?", approve=False) == ["Rowing boat"]
    assert len(helper.menus()) == 1 and "under Projects & Aspirations" in helper.menus()[0]["menu"]
