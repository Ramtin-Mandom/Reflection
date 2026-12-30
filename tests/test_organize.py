"""Splitting and merging contexts at the end of a session: when it is offered, what may be proposed, one commit and its Undo.
Temporary storage, fake providers, synthetic text only."""
import json
import threading

import pytest

from app import goals_repo, recall, reorganize
from app.controller import Controller
from app.domain import Feeling
from fakes import FakeProvider, Helper, adapters, end_session, is_for, observe, seen, settle, use_agents

pytestmark = pytest.mark.integration
APP = ("the Reflection journal app got a", "screen after the prototype review with testers, and the code for its page was rewritten")
OTHER = ("a robot arm of cardboard moved its", "joint for the first time, and the servo motor needed a stronger battery")
IDEA = ("an idea for a novel about", "came up while walking, with a lighthouse keeper as narrator")
AIM = ("a general ambition is to", "before turning thirty, whatever else gets finished")


def fill(kind, n, tokens):
    """A note of about `tokens` estimated tokens."""
    text = f"On step {n}, {kind[0]} word{n} {kind[1]}."
    while recall.tokens(text) < tokens:
        text += f" Detail {len(text)}."
    return text[:tokens * 3]


@pytest.fixture
def env(tmp_path):
    main, helper = FakeProvider(), Helper()
    helper.organize = {"decision": "keep", "reason": "", "children": [], "merge": {"keep": "", "close": ""}}
    plain = helper.answer

    def answer(prompt, schema):
        if is_for(schema, reorganize.schema()):
            found = helper.organize
            return found(json.loads(prompt)) if callable(found) else found
        return plain(prompt, schema)
    helper.answer = answer
    ctl = Controller(str(tmp_path), adapters=adapters(main, helper))
    use_agents(ctl)
    ctl.set_up_tree()
    ctl.set_settings(feeling=Feeling.LOST)
    at = {n.name: n.id for n in ctl.tree().values()}
    yield ctl, helper, at
    ctl.shutdown()


def grow(ctl, at):
    """The plan's example: 4,800 tokens of which 2,200 are about one project, 1,400 about others, 800 ideas and 400 ambitions."""
    projects, ids = at["Projects & Aspirations"], {}
    for kind, name, n, tokens in ((APP, "app", 11, 200), (OTHER, "other", 7, 200), (IDEA, "idea", 4, 200), (AIM, "aim", 2, 200)):
        ids[name] = [ctl.add_observation([projects], fill(kind, i, tokens), f"2026-{1 + i % 11:02d}-10") for i in range(n)]
    ctl.correct_observation(ids["app"][0], context_ids=[projects, at["Education"]])
    # Told on different days, not all in one sitting.
    with ctl.store:
        ctl.store.execute("UPDATE personal_observations SET recorded_utc = event_date || 'T10:00:00+00:00'")
    return projects, ids


def ending(ctl, helper, text="I sorted my desk for the projects.", section="Projects & Aspirations"):
    if ctl.session() and ctl.session()["state"] == "reviewed":
        ctl.new_session()
        ctl.set_settings(feeling=Feeling.LOST)
    ctl.select_context(next(n.id for n in ctl.tree().values() if n.name == section))
    ctl.write_journal(text)
    helper.found = {"observations": observe(seen(text, section))}
    return end_session(ctl)


def by_words(*parts):
    """A split as the sub-agent would answer it: notes that hold the given words go to a part."""
    def answer(r):
        existing, new = [], []
        for name, about, word in parts:
            use = next((s["id"] for s in r["inside"] if s["name"] == name), "")
            notes = [n["id"] for n in r["notes"] if word in n["text"]]
            rest = {"notes": notes, "overview": f"I work on this: {name}.", "sources": notes[:1]}
            existing.append({"use": use, **rest}) if use else new.append({"name": name, "about": about, **rest})
        return {"decision": "split", "reason": "Two projects with a history of their own.", "existing": existing, **dict(zip(reorganize.SLOTS, new)), "merge": {"keep": "", "close": ""}}
    return answer


SPLIT = by_words(("Reflection", "The journal app: prototype, screens and testers", "journal app"),
                 ("Other prototypes", "Robot arm and other built things", "robot arm"))


def where(ctl, oid):
    return set(ctl.observation(oid)["context_ids"])


def test_the_large_branch_is_declined_offered_later_interrupted_retried_and_undone(env):
    ctl, helper, at = env
    projects, ids = grow(ctl, at)
    goal = ctl.add_goal("Finish the prototype", [projects])
    before = {o: (where(ctl, o), ctl.observation(o)["version"], ctl.observation(o)["text"]) for g in ids.values() for o in g}
    sid = ending(ctl, helper)
    p = ctl.processing_for(sid)
    assert p.state == "organize" and 4700 <= p.branch.tokens <= 4950 and p.branch.why == "size"
    sent = len(helper.calls)
    ctl.keep_structure(sid)                                               # declined: saved, nothing sent
    assert len(helper.calls) == sent and ctl.session(sid)["state"] == "reviewed" and ctl.last_commit(sid)["record"]["structure"]["kind"] == "declined"
    sid = ending(ctl, helper, "I bought a folder for the projects.")
    assert ctl.session(sid)["state"] == "reviewed"                        # not asked again so soon

    ctl.ask_organize(projects)
    late = threading.Event()
    helper.block = None
    sid = ending(ctl, helper, "I labelled the folder.")
    p = ctl.processing_for(sid)
    assert p.state == "organize" and p.branch.why == "asked"
    helper.block = late
    ctl.organize(sid)
    p.token.cancel()
    settle(ctl)
    assert p.state == "organize" and ctl.last_commit(sid) is None         # interrupted: nothing lost, nothing changed
    helper.block, helper.organize = None, SPLIT
    ctl.organize(sid)
    settle(ctl)
    assert p.state == "organized"
    sizes = p.plan.sizes()
    assert 2150 <= sizes["Reflection"][1] <= 2250 and 1350 <= sizes["Other prototypes"][1] <= 1450
    assert sum(after for _, after in sizes.values()) == sizes["Projects & Aspirations"][0]
    ctl.accept_organization(sid)
    tree = {n.name: n for n in ctl.tree().values()}
    app, other = tree["Reflection"].id, tree["Other prototypes"].id
    assert tree["Reflection"].parent == projects and tree["Reflection"].use == "auto"
    assert where(ctl, ids["app"][0]) == {app, at["Education"]} and all(where(ctl, o) == {app} for o in ids["app"][1:])
    assert all(where(ctl, o) == {other} for o in ids["other"]) and all(where(ctl, o) == {projects} for o in ids["idea"] + ids["aim"])
    assert all((ctl.observation(o)["version"], ctl.observation(o)["text"]) == v[1:] for o, v in before.items())
    assert [c["id"] for c in ctl.goal_contexts(goal)] == [projects] and ctl.section_overview(app)["overview"] == "I work on this: Reflection."
    found = ctl.memory_index().search("journal app word3 screen prototype", list(ctl.eligible().allowed), (), ())
    assert ids["app"][0] in found.matches                                 # recall still reaches a moved note, once

    out = ctl.undo_commit(sid)
    assert "Reflection" not in out["kept"] and not {"Reflection", "Other prototypes"} & {n.name for n in ctl.tree().values()}
    assert all(where(ctl, o) == v[0] for o, v in before.items())


def test_what_the_user_did_after_a_split_survives_its_undo(env):
    ctl, helper, at = env
    projects, ids = grow(ctl, at)
    helper.organize = SPLIT
    sid = ending(ctl, helper)
    ctl.organize(sid)
    settle(ctl)
    ctl.accept_organization(sid)
    app = next(n.id for n in ctl.tree().values() if n.name == "Reflection")
    own = ctl.add_observation([app], "A note I filed here myself.")
    ctl.correct_observation(ids["app"][1], context_ids=[at["Career"]])
    out = ctl.undo_commit(sid)
    assert "Reflection" in out["kept"] and where(ctl, own) == {app} and where(ctl, ids["app"][1]) == {at["Career"]} and where(ctl, ids["app"][2]) == {projects}


def test_unticked_notes_stay_and_a_changed_note_stops_only_the_split(env):
    ctl, helper, at = env
    projects, ids = grow(ctl, at)
    helper.organize = SPLIT
    sid = ending(ctl, helper)
    ctl.organize(sid)
    settle(ctl)
    plan = ctl.processing_for(sid).plan
    with pytest.raises(ValueError, match="too few occasions"):
        ctl.accept_organization(sid, [set(ids["app"][:2]), set(ids["other"])])
    ctl.correct_observation(ids["app"][3], text="It was another thing entirely.")
    ctl.accept_organization(sid, [set(ids["app"][1:]), set(ids["other"])])
    rec = ctl.last_commit(sid)["record"]
    assert rec["structure"]["kind"] == "changed" and rec["observations"] and "Reflection" not in {n.name for n in ctl.tree().values()}
    assert all(where(ctl, o) == {projects} for o in ids["other"]) and plan.kind == "split"


@pytest.mark.parametrize("answer, why", [
    (by_words(("Everything", "All projects and ideas", "On step")), "new name"),
    (by_words(("Reflection", "The journal app and its screens", "journal app"), ("Journal", "The journal app and its screens", "robot arm")), "about the same"),
    (by_words(("Novel", "Ideas for the novel", "word1 ")), "too few occasions"),
    (by_words(("First half", "Notes of many kinds together", "word"), ("Second half", "What was done step by step", "word")), "several parts"),
])
def test_a_useless_split_is_not_shown(env, answer, why):
    ctl, helper, at = env
    projects, ids = grow(ctl, at)
    helper.organize = answer
    sid = ending(ctl, helper)
    ctl.organize(sid)
    settle(ctl)
    rec = ctl.last_commit(sid)["record"]
    assert rec["structure"]["kind"] == "refused" and why in rec["structure"]["why"] and all(where(ctl, o) == {projects} for o in ids["other"])


def test_two_children_are_put_together_with_their_goals_and_back_again(env):
    ctl, helper, at = env
    projects = at["Projects & Aspirations"]
    robot, arm = ctl.add_child_context(projects, "Robot"), ctl.add_child_context(projects, "Robot arm")
    shared = [ctl.add_observation([robot, arm], f"The robot arm moved joint {i}.", f"2026-0{i + 1}-02") for i in range(3)]
    only = ctl.add_observation([arm], "The arm needs a battery.")
    goal = ctl.add_goal("Build the arm", [arm])
    ctl.ask_organize(projects)

    def merge(r):
        labels = {s["name"]: s["id"] for s in r["inside"]}
        return {"decision": "merge", "reason": "They hold the same.", "children": [], "merge": {"keep": labels["Robot"], "close": labels["Robot arm"]}}
    helper.organize = merge
    sid = ending(ctl, helper)
    ctl.organize(sid)
    settle(ctl)
    ctl.accept_organization(sid)
    assert "Robot arm" not in {n.name for n in ctl.tree().values()} and "Robot arm" not in {c["name"] for c in ctl.contexts()}
    assert where(ctl, only) == {robot} and all(where(ctl, o) == {robot} for o in shared) and [c["id"] for c in ctl.goal_contexts(goal)] == [robot]
    ctl.new_session()
    ctl.current.context_ids = [arm]                                       # a choice from before the merge
    assert [c["id"] for c in ctl.selected_contexts()] == [robot]
    ctl.current.context_ids = []
    ctl.undo_commit(sid)
    assert where(ctl, only) == {arm} and all(where(ctl, o) == {robot, arm} for o in shared) and goals_repo.goal_context_ids(ctl.store, goal) == [arm]


def test_a_recurring_topic_is_offered_early_and_an_excluded_note_is_never_sent(env):
    ctl, helper, at = env
    projects = at["Projects & Aspirations"]
    ids = [ctl.add_observation([projects], fill(APP, i, 200), f"2026-0{i + 1}-10") for i in range(4)]
    closed = ctl.create_context("Closed")
    ctl.place_context(closed, None, use="excluded")
    ctl.correct_observation(ids[3], context_ids=[projects, closed])
    with ctl.store:
        ctl.store.execute("UPDATE personal_observations SET topic = 'Reflection app', recorded_utc = event_date || 'T10:00:00+00:00'")
    sid = ending(ctl, helper)
    p = ctl.processing_for(sid)
    assert p.branch.why == "topic" and p.branch.topic == "reflection app" and "word2" in p.branch.text and "word3" not in p.branch.text
    ctl.close_without_summary(sid)


def test_the_answer_format_has_room_for_two_new_subsections_and_no_more(env):
    ctl, helper, at = env
    grow(ctl, at)
    sid = ending(ctl, helper)
    branch, seen_formats = ctl.processing_for(sid).branch, []
    helper.organize, plain = SPLIT, helper.answer
    helper.answer = lambda prompt, schema: (seen_formats.append(schema), plain(prompt, schema))[1]
    ctl.organize(sid)
    settle(ctl)
    form = seen_formats[-1]["properties"]
    assert ctl.processing_for(sid).state == "organized"
    assert [k for k in form if k.startswith("new_")] == ["new_1", "new_2"] and set(seen_formats[-1]["required"]) == set(form)
    assert form["decision"]["enum"] == ["keep", "split"]                                      # nothing inside could be merged
    offered = form["new_1"]["properties"]["notes"]["items"]["enum"]
    assert offered == [k for k, n in branch.labels.items() if isinstance(n, reorganize.Note)]


def test_what_could_only_be_refused_is_not_offered():
    labels = ["N1", "N2", "C1", "C2"]
    deep = reorganize.schema(labels, room=False, movable=["N1"], joinable=[])["properties"]
    assert not [k for k in deep if k.startswith("new_")] and deep["decision"]["enum"] == ["keep", "split"]
    assert deep["existing"]["items"]["properties"]["use"]["enum"] == ["C1", "C2"] and deep["existing"]["items"]["properties"]["notes"]["items"]["enum"] == ["N1"]
    assert reorganize.schema(["N1"], room=False)["properties"]["decision"]["enum"] == ["keep"]
    assert "merge" in reorganize.schema(labels)["properties"]["decision"]["enum"]


@pytest.mark.parametrize("shape", ["one list", "slots"])
def test_three_new_parts_are_refused_whatever_the_format_allowed(env, shape):
    """Python still decides: a client that ignores the format, or an answer in the earlier one, gets no further."""
    ctl, helper, at = env
    grow(ctl, at)

    def answer(r):
        found = SPLIT(r)
        parts = [{"use": "", **found[k]} for k in reorganize.SLOTS]
        ideas = [n["id"] for n in r["notes"] if IDEA[1] in n["text"]]
        third = {"use": "", "name": "Loose ideas", "about": "Ideas for later", "notes": ideas, "overview": "", "sources": []}
        return {**{k: found[k] for k in ("decision", "reason", "merge")}, **({"children": [*parts, third]} if shape == "one list" else {"existing": [third], **{k: found[k] for k in reorganize.SLOTS}})}
    helper.organize = answer
    sid = ending(ctl, helper)
    ctl.organize(sid)
    settle(ctl)
    assert ctl.processing_for(sid) is None or ctl.processing_for(sid).state not in ("organize", "organized")
    assert not {"Reflection", "Other prototypes", "Loose ideas"} & {n.name for n in ctl.tree().values()}


def test_an_empty_second_slot_is_no_part():
    empty = {"name": "", "about": "", "notes": [], "overview": "", "sources": []}
    assert reorganize._proposed({"existing": [], "new_1": {**empty, "name": "Robot"}, "new_2": empty}) == [{**empty, "name": "Robot"}]
    assert reorganize._proposed({"children": [{"use": "C1"}]}) == [{"use": "C1"}]
