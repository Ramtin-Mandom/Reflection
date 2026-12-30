"""People, occasions and periods: nothing merges by a name, everything rests on a note, and every decision can be undone.
Synthetic records only."""
import pytest

from app import contexts_repo, entity_repo as people, ledger, personal_repo as repo


@pytest.fixture
def notes(conn):
    work, home = contexts_repo.create_context(conn, "Teaching"), contexts_repo.create_context(conn, "Partner")
    texts = {"loan": ("Tom the chemistry teacher lent me his projector until the holidays.", "2026-11-20", work, "Tom", "chemistry teacher"),
             "evening": ("Tom, my partner, wants quiet evenings.", "2026-11-22", home, "Tom", "partner"),
             "class": ("Tom changed the plan for the lab.", "2026-11-25", work, "Tom", "")}
    out = {"work": work, "home": home}
    for key, (text, day, ctx, name, role) in texts.items():
        out[key] = repo.add_observation(conn, [ctx], text, day)
        with conn:
            out[f"m_{key}"] = people.insert_mention(conn, out[key], name, role=role)
    return out


def test_a_shared_name_waits_for_the_user_and_two_toms_stay_two(conn, notes):
    [group] = people.to_review(conn)
    assert group["name"] == "Tom" and len(group["mentions"]) == 3 and group["candidates"] == []
    _, teacher = people.assign(conn, [notes["m_loan"], notes["m_class"]])
    _, partner = people.assign(conn, [notes["m_evening"]], name="Tom")
    found = people.people(conn)
    assert teacher != partner and found[teacher].known_as == "chemistry teacher" and found[partner].known_as == "partner"
    assert found[teacher].notes == {notes["loan"], notes["class"]} and people.to_review(conn) == []


def test_a_mistaken_match_is_split_and_undone(conn, notes):
    _, tom = people.assign(conn, [notes["m_loan"], notes["m_evening"], notes["m_class"]])
    assert people.people(conn)[tom].roles.keys() == {"chemistry teacher", "partner"}
    op, other = people.split(conn, tom, [notes["m_evening"]])
    found = people.people(conn)
    assert found[tom].roles.keys() == {"chemistry teacher"} and found[other].roles.keys() == {"partner"}
    assert found[other].notes == {notes["evening"]}
    assert people.undo(conn, op)["kept"] == 0
    found = people.people(conn)
    assert other not in found and found[tom].roles.keys() == {"chemistry teacher", "partner"} and len(found[tom].notes) == 3
    with pytest.raises(ValueError):
        people.split(conn, tom, [notes["m_loan"], notes["m_evening"], notes["m_class"]])


def test_two_names_of_one_person_merge_and_come_apart_again(conn, notes):
    hale = repo.add_observation(conn, [notes["work"]], "Mr Hale retires in summer.", "2026-12-01")
    with conn:
        m = people.insert_mention(conn, hale, "Mr Hale", role="chemistry teacher")
    _, tom = people.assign(conn, [notes["m_loan"]])
    _, other = people.assign(conn, [m])
    op = people.merge(conn, tom, other)
    assert people.people(conn).keys() == {tom} and people.people(conn)[tom].names == {"Tom", "Mr Hale"}
    people.undo(conn, op)
    assert people.people(conn)[other].notes == {hale} and people.people(conn)[tom].names == {"Tom"}


def test_a_later_decision_survives_the_undo_of_an_earlier_one(conn, notes):
    op, tom = people.assign(conn, [notes["m_loan"], notes["m_class"]])
    people.release(conn, [notes["m_class"]])
    out = people.undo(conn, op)
    assert out["kept"] >= 1 and people.mentions(conn, "m.id = ?", (notes["m_loan"],))[0]["status"] == "unresolved"
    assert people.mentions(conn, "m.id = ?", (notes["m_class"],))[0]["status"] == "unresolved"


def test_a_retelling_counts_once_and_a_wrong_match_can_be_parted(conn, notes):
    again = repo.add_observation(conn, [notes["work"]], "I still have the projector from Tom.", "2026-12-02")
    extra = repo.add_observation(conn, [notes["work"]], "The projector has a broken lens.", "2026-12-02")
    with conn:
        event = people.join_event(conn, again, notes["loan"], "tentative", "op1")
        assert people.join_event(conn, extra, again, "tentative", "op1") == event
    assert people.event_notes(conn, event) == [notes["loan"], again, extra]
    entries = {e.id: e.event for e in repo.history(conn, contexts_repo.get_context(conn, notes["work"]))}
    assert entries[again] != event                          # a proposal pulls nothing along yet
    people.settle_event(conn, again, True)
    entries = {e.id: e.event for e in repo.history(conn, contexts_repo.get_context(conn, notes["work"]))}
    assert entries[again] == entries[notes["loan"]] == event and entries[notes["class"]] != event
    assert len(people.events_to_review(conn)) == 1
    op = people.settle_event(conn, extra, False)
    assert people.event_notes(conn, event) == [notes["loan"], again] and repo.observation(conn, extra)["text"].startswith("The projector")
    people.undo(conn, op)
    assert people.event_notes(conn, event) == [notes["loan"], again, extra]


def test_a_role_ends_and_another_begins_without_claiming_today(conn, notes):
    text = "Tom taught me from March through June. In July we became colleagues."
    oid = repo.add_observation(conn, [notes["work"]], text, "2026-07")
    with conn:
        a = people.insert_mention(conn, oid, "Tom", role="teacher", detail={"kind": "teacher", "from": "2026-03", "until": "2026-06", "words": "from March through June"})
        b = people.insert_mention(conn, oid, "Tom", role="colleague", detail={"kind": "colleague", "from": "2026-07", "until": "", "words": "in July"})
    _, tom = people.assign(conn, [a, b])
    teacher, colleague = people.periods(conn, tom)
    assert people.held_on(teacher, "2026-05") is True and people.held_on(colleague, "2026-05-10") is False
    assert people.held_on(teacher, "2026-07") is False and people.held_on(colleague, "2026-07") is True
    assert people.held_on(colleague, "2026-12") is False or people.held_on(colleague, "2026-12") is None
    assert "end not stated" in people.period_label(colleague)
    repo.correct_observation(conn, oid, text=text.replace("June", "May"))
    assert {p["status"] for p in people.periods(conn, tom)} == {"stale"}               # its dates rest on words that changed
    assert people.people(conn)[tom].notes == {oid}                                      # who is meant didn't


def test_a_correction_or_deletion_takes_what_rested_on_it_along(conn, notes):
    _, tom = people.assign(conn, [notes["m_loan"]])
    repo.correct_observation(conn, notes["loan"], text="Anna the chemistry teacher lent me her projector.")
    assert people.people(conn)[tom].roles == {"chemistry teacher": notes["loan"]} and people.people(conn)[tom].names == set()
    assert people.to_review(conn)[0]["mentions"][0]["status"] == "disputed" or len(people.to_review(conn)) == 1
    repo.delete_observation(conn, notes["loan"])
    assert tom not in people.people(conn)
    assert conn.execute("SELECT COUNT(*) FROM personal_revisions WHERE record_id IN (?, ?)", (notes["m_loan"], notes["loan"])).fetchone()[0] == 0


def test_names_and_roles_of_a_closed_note_are_unknown(conn, notes):
    _, tom = people.assign(conn, [notes["m_loan"], notes["m_class"]])
    _, partner = people.assign(conn, [notes["m_evening"]], name="Tom")
    open_ = people.people(conn, lambda oid: oid == notes["class"])
    assert open_.keys() == {tom} and open_[tom].roles == {}


def test_confusing_two_people_opens_the_question_again(conn, notes):
    people.assign(conn, [notes["m_loan"]])
    people.assign(conn, [notes["m_evening"]], name="Tom")
    with conn:
        assert people.confuse(conn, "I may have mixed up the two Toms.", "op9") == 2
    assert {m["status"] for m in people.mentions(conn, "m.id IN (?, ?)", (notes["m_loan"], notes["m_evening"]))} == {"disputed"}
    people.undo(conn, "op9")
    assert len(people.people(conn)) == 2 and ledger.row(conn, "mention", notes["m_loan"])["status"] == "confirmed"
