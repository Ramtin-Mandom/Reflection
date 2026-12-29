"""Which sections a message gets background from: tags, the record and the last topics together. The people, notes and
wordings are not those of the benchmark."""
import dataclasses

import pytest

from app import contexts_repo, db, goals_repo, personal_repo, retrieval
from app.memory_index import Found, MemoryIndex

NOTES = (
    ("Choir", "2026-03-02", "I asked Wanda to take the solo from me."), ("Choir", "2026-04-10", "The solo went to Wanda in the end."),
    ("Choir", "2025-12-20", "Our winter performance was sold out."), ("Choir", "2026-05-01", "I practise breathing before every rehearsal."),
    ("Choir", "2026-05-09", "The rehearsal ran late again."), ("Choir", "2026-05-16", "I skipped a rehearsal."),
    ("Garden", "2026-04-01", "The greenhouse lost two panes."), ("Garden", "2026-04-20", "Marius fixed the greenhouse door."),
    ("Garden", "2025-09-14", "I harvested beans with Marius."),
    ("Clinic", "2024-10-01", "I qualified as a nurse and got a job at the clinic."), ("Clinic", "2026-02-11", "Marius covers my late shifts."),
    ("Clinic", "2026-05-12", "The audit was brutal."))


@pytest.fixture
def ask():
    conn = db.connect()
    ids = {n: contexts_repo.create_context(conn, n) for n in ("Choir", "Garden", "Clinic")}
    for section, day, text in NOTES:
        personal_repo.add_observation(conn, [ids[section]], text, day)
    goals_repo.create_goal(conn, "Repaint the shed", [ids["Garden"]], milestones=[{"title": "Choose a varnish"}])
    names, index = {v: k for k, v in ids.items()}, MemoryIndex(conn)

    def plan(message, tags=(), last=(), sections=tuple(ids), **changes):
        contexts = [contexts_repo.get_context(conn, ids[n]) for n in sections]
        cfg = dataclasses.replace(retrieval.Config(), **changes)
        p = retrieval.plan(message, contexts, None if tags is None else [ids[t] for t in tags], [{ids[n] for n in last}] if last else [],
                           index.search(message, [c["id"] for c in contexts]), cfg)
        p.named = [names[c.context_id] for c in p.included()]
        p.side = {names[c.context_id]: c.notes for c in p.choices if c.role == "side"}
        return p
    return plan


@pytest.mark.parametrize("message, sections", [
    ("What did I ask Wanda for?", ["Choir"]),                            # who that is, only the record knows
    ("How did the greenhouse problem end?", ["Garden"]),
    ("The audit is keeping me awake.", ["Clinic"]),                      # a known thing, although nothing is asked
    ("Rehearsal tonight.", ["Choir"]),                                   # what several notes of one section share
    ("Why is the sky blue?", []), ("My neighbour's audit firm moved.", []),          # one shared word opens nothing
    ("Do beans need sun?", [])])
def test_the_record_makes_up_for_a_missing_tag(ask, message, sections):
    assert ask(message).named == sections


def test_a_wrong_tag_does_not_hide_the_right_section(ask):
    assert "Choir" in ask("What did I ask Wanda for?", ["Clinic"]).named
    p = ask("What did I agree with Wanda back then about the solo?", ["Clinic"])
    assert p.named == ["Choir"]                                          # a look back: the unsupported tag brings no old notes


def test_a_right_tag_needs_no_support(ask):
    assert ask("I'm worn out.", ["Clinic"]).named == ["Clinic"] == ask("I'm worn out.", ["Clinic"], strategy="tags").named


def test_too_many_tags_are_cut_down_for_a_question_with_a_clear_place(ask):
    assert ask("What did I ask Wanda for?", ["Choir", "Garden", "Clinic"]).named == ["Choir"]


def test_a_name_known_in_several_places_opens_none_of_them_alone(ask):
    p = ask("Marius wrote to me.")
    assert p.named == [] and {c.parts["name"] < 1 for c in p.choices} == {True}
    assert ask("Did Marius fix the greenhouse?").named == ["Garden"]
    assert ask("Marius wrote to me.", ["Clinic"]).named == ["Clinic"]


def test_a_section_only_touched_on_shows_only_the_notes_that_are_named(ask):
    p = ask("I felt proud today. I felt sad about the audit, though.", ["Choir", "Clinic"])
    assert p.named == ["Choir", "Clinic"] and len(p.side["Clinic"]) == 1
    assert ask("I felt proud today. I felt tired after work.", ["Choir", "Clinic"]).named == ["Choir"]
    assert ask("I felt proud today. I felt sad about the audit, though.", ["Choir"]).named == ["Choir"]


def test_a_short_follow_up_stays_with_the_topic_unless_it_names_another(ask):
    assert ask("And why was that?", last=["Garden"]).named == ["Garden"]
    assert ask("And what did Wanda say?", last=["Garden"]).named == ["Choir"]
    assert ask("What a grey morning.", last=["Garden"]).named == []


def test_with_one_section_a_question_about_oneself_has_one_place_to_look(ask):
    assert ask("What usually calms me?", sections=["Choir"]).named == ["Choir"]
    assert ask("What usually calms me?").named == [] and ask("How far is the moon?", sections=["Choir"]).named == []


def test_a_goal_alone_does_not_open_its_section(ask):
    p = ask("Which varnish dries fastest?")
    assert p.named == [] and p.choices[0].score < retrieval.Config().include


def test_the_strategies_differ_only_in_what_they_use(ask):
    question, wrong = "What did I ask Wanda for?", ["Clinic"]
    assert ask(question, strategy="tags").named == [] and ask(question, wrong, strategy="tags").named == ["Clinic"]
    assert ask(question, strategy="fallback").named == ["Choir"] and ask(question, wrong, strategy="fallback").named == ["Clinic"]
    assert "Choir" in ask(question, wrong, strategy="hybrid").named


def test_every_section_says_why_it_was_ranked(ask):
    p = ask("What did I ask Wanda for?", ["Clinic"])
    best = p.choices[0]
    assert best.parts["name"] == 1.0 and best.parts["asks"] == 0.2 and best.score >= sum(best.parts.values()) - 0.01
    assert ask("What did I ask Wanda for?", ["Clinic"]).choices == p.choices          # the same every time


# ---------------------------------------------------------------- messages that lean on the one before

@pytest.mark.parametrize("message", [
    "What about last time?", "And what happened after that?", "Why do I keep doing that?", "And March will be worse.", "What did I tell him?",
    "How did I deal with it previously?", "Was that before or after?", "And on Friday?", "The second one went better.", "I did get through it, though.", "She said yes!"])
def test_a_message_that_leans_on_the_last_one_stays_with_its_topic(ask, message):
    assert ask(message, last=["Choir"]).named == ["Choir"]
    assert ask(message).named == []                                      # with nothing before it, nothing is guessed


@pytest.mark.parametrize("message", [
    "It's raining again.", "Another thing: what did she want?", "By the way, how do I do that?", "That was hard.", "Thanks, that helps.", "That's all for today.",
    "I bought a kettle this morning.", "Who won the match?", "Enough. What do they cook there?"])
def test_a_new_subject_a_reaction_and_a_goodbye_do_not(ask, message):
    assert ask(message, last=["Choir"]).named == [] and not ask(message, last=["Choir"]).follow


def test_a_message_that_names_its_subject_leaves_the_last_topic(ask):
    p = ask("And what did Wanda say about the solo?", last=["Clinic"])
    assert p.named == ["Choir"] and p.follow == []
    assert ask("And the audit?", ["Clinic"], last=["Garden"]).named == ["Clinic"]


def test_one_empty_turn_is_stepped_over_and_no_more(ask):
    choir = ask("Rehearsal tonight.").choices[0].context_id
    contexts = [{"id": choir, "name": "Choir"}]
    found = Found({}, 0, {}, {})
    follow = lambda m, earlier: retrieval.plan(m, contexts, [], earlier, found, retrieval.Config()).follow  # noqa: E731
    assert follow("What did I tell him?", [{choir}, set()]) == [choir]
    assert follow("What did I tell him?", [{choir}, set(), set()]) == []
    assert follow("And then?", [{choir}, set()]) == []                   # it may mean the turn in between
