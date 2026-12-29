"""Which notes of a matched section go with a message. The people, notes and wordings are not those of the benchmark."""
import dataclasses
from datetime import date

import pytest

from app import evidence, recall
from app.personal_repo import Entry

TODAY = date(2026, 12, 20)
CHOIR = {"id": "c1", "name": "Choir"}
NOTES = [
    ("2021-09", "I joined the choir as an alto."),
    ("2022-05", "Our spring tour went to the lakes. The bus broke down twice."),
    ("2023-02", "I lost my voice for a month and could not sing."),
    ("2023-03", "Steaming every evening helped my voice to recover."),
    ("2023-11", "Wanda became our conductor."),
    ("2024-04", "I agreed with Wanda that I only sing on Thursdays."),
    ("2024-06", "The choir bought new folders. They are green."),
    ("2024-10", "Wanda moved the rehearsals to the old school."),
    ("2025-01", "Wanda and I changed our agreement: Thursdays and one weekend a year."),
    ("2025-03", "The heating at the old school failed. We sang in coats."),
    ("2025-06", "I sang a duet with Teodor at the summer party."),
    ("2025-11", "A newcomer asked me where to buy the folders."),
    ("2026-02", "I felt left behind when others got the solos."),
    ("2026-05", "The treasurer collected the yearly fee."),
    ("2026-12-10", "We rehearse for the concert on 22 December."),
]


def notes(rows=NOTES, **more):
    return [Entry(f"n{i:06}", 1, text, day, **more.get(f"n{i}", {})) for i, (day, text) in enumerate(rows)]


def ask(message, items=None, level=1, before="", delivered=(), ranker=True, **limits):
    items, out = items or notes(), []
    r = evidence.Ranker(message, before, dataclasses.replace(evidence.Limits(), **limits)) if ranker else None
    got = recall.select([{"context": CHOIR, "level": level, "entries": items, "overview": None}], message, delivered, TODAY, out, ranker=r)[0]
    texts = {e.id: e.text for e in items}
    return [texts[x["id"]] for x in out if x["sent"]], got


@pytest.mark.parametrize("message, kind", [
    ("When did I join the choir?", "fact"), ("What did I agree with Wanda?", "agreement"), ("What helped me get my voice back last time?", "strategy"),
    ("How did I deal with it back then?", "strategy"), ("I feel left behind again.", "feeling"), ("Why do I keep skipping rehearsals?", "pattern"),
    ("Nothing ever works out.", "pattern"), ("What was my longest break?", "pattern"), ("Show me the full history.", "everything"), ("The concert is on Tuesday.", "plain")])
def test_the_wording_tells_what_kind_of_answer_is_needed(message, kind):
    assert evidence.intent(message) == kind


@pytest.mark.parametrize("message, needed", [
    ("When did I join the choir?", "I joined the choir as an alto."),
    ("Who did I sing the duet with?", "I sang a duet with Teodor at the summer party."),
    ("When did the bus break down?", "Our spring tour went to the lakes. The bus broke down twice.")])
def test_a_question_for_one_fact_gets_it_and_little_else(message, needed):
    sent, _ = ask(message, level=3)
    assert needed in sent and len(sent) <= 8


def test_an_agreement_comes_with_what_changed_it_later():
    sent, _ = ask("What did I agree with Wanda?")
    assert {"I agreed with Wanda that I only sing on Thursdays.", "Wanda and I changed our agreement: Thursdays and one weekend a year."} <= set(sent)
    assert "The choir bought new folders. They are green." not in sent


def test_a_strategy_comes_with_its_circumstances():
    sent, _ = ask("What helped my voice last time?", level=3)
    assert {"I lost my voice for a month and could not sing.", "Steaming every evening helped my voice to recover."} <= set(sent)
    assert len(sent) <= 8


def test_an_old_note_that_fits_beats_the_newest_ones():
    r = evidence.Ranker("What happened with my voice in 2023?")
    kept, _ = r.keep(notes(), notes())
    assert [e.date for e in kept[:2]] == ["2023-03", "2023-02"] or [e.date for e in kept[:2]] == ["2023-02", "2023-03"]
    assert "2026-12-10" not in [e.date for e in kept]                    # a question about then isn't given what is new


def test_when_the_words_say_nothing_no_note_is_picked_by_chance():
    """A message and the note it needs may share no word: then a short section goes out as before, thinned out only when long."""
    few = notes(NOTES[:9])
    assert len(ask("Everything is grey.", few)[0]) == len(few)
    sent, _ = ask("I'm worn out.")
    assert evidence.Limits().most_blind == len(sent) and NOTES[-1][1] in sent and NOTES[0][1] in sent       # the newest and the whole period


def test_what_was_told_together_or_belongs_together_stays_together():
    rows = [("2026-12-01", "Teodor paid half of the hall."), ("2026-12-01", "The other half is due in January."), *NOTES]
    items = [dataclasses.replace(e, session_id="s1") if i < 2 else e for i, e in enumerate(notes(rows))]
    assert "The other half is due in January." in ask("When does Teodor pay the hall?", items)[0]
    against = Entry("x", 1, "Once I asked for it and it was fine.", "2025-08", stance="contradict", theme="t")
    items = [*notes(), Entry("y", 1, "I never ask Wanda for a solo.", "2025-07", theme="t"), against]
    assert against.text in ask("I never ask Wanda for a solo.", items)[0]              # a counterexample isn't left out


def test_everything_means_everything():
    assert len(ask("Tell me everything about the choir, the full history.")[0]) == len(NOTES) == len(ask("Hello.", ranker=False)[0])


def test_the_agent_is_told_that_there_is_more_and_never_gets_a_note_twice():
    _, first = ask("Who did I sing the duet with?")
    assert first.more > 0 and f"{first.more} other note" in first.text
    again, _ = ask("When did I join the choir?", delivered=first.refs, level=2)
    assert again and not set(first.refs) & {f"entry:{e.id}@1" for e in notes() if e.text in again}
    everything = [e.ref for e in notes()]
    assert ask("When did I join the choir?", delivered=everything)[0] == []


def test_a_follow_up_uses_the_message_before_it():
    sent, _ = ask("And what happened after that?", before="When did I lose my voice?", level=3, most_blind=4)
    assert "Steaming every evening helped my voice to recover." in sent
    alone, _ = ask("Where did Wanda move the rehearsals?", before="When did I lose my voice?")
    assert alone == ask("Where did Wanda move the rehearsals?")[0] and len(alone) < len(NOTES) / 2        # a message that speaks for itself needs no help


def test_a_name_that_is_everywhere_in_a_section_tells_little():
    items = notes([(f"2025-{m:02}", f"Wanda sent a letter number {m}.") for m in range(1, 10)] + [("2025-11", "Wanda broke her wrist.")])
    p = evidence.Ranker("How is Wanda's wrist?").points(items)
    assert p["n000000"].get("names") == evidence.Limits().known_name and sum(p["n000009"].values()) > sum(p["n000000"].values()) + 1


def test_the_ranker_only_leaves_out_and_the_limits_stay():
    long = notes([(f"2026-12-{d:02}", f"Rehearsal note {d}: " + "la " * 150) for d in range(1, 10)])
    for level in (1, 2, 3):
        ranked, _ = ask("How was the rehearsal?", long, level)
        assert ranked and sum(recall.tokens(x) for x in ranked) <= recall.PAGE_TOKENS + recall.RECENT_TOKENS
    old = Entry("d", 1, "I joined the choir twice.", "2020", status="disputed")
    assert old.text not in ask("When did I join the choir?", [*notes(), old])[0]


def test_a_long_section_mentioned_for_the_first_time_shows_the_note_that_was_asked_for():
    """Both old notes have the same words of the question. Only one of them says what was agreed."""
    agreed, newest = "Wilma and I agreed to share the caravan every second week.", "Wilma sold the caravan."
    rows = [("2024-11-02", "Wilma and I cleaned the caravan."), ("2025-01-13", agreed), ("2025-04-09", "Wilma brought the caravan back too late."), ("2025-11-09", newest)]
    rows += [(f"2026-0{1 + i % 6}-1{i % 9}", f"I worked on part {i} of a long and dull report about pipes, valves, seals and pumps in hall {i}.") for i in range(80)]
    pick = lambda ranker: [t for t in ask("What did Wilma and I agree about the caravan?", notes(rows), ranker=ranker)[0] if "caravan" in t]  # noqa: E731
    assert pick(False) == [newest] and pick(True) == [agreed, newest]             # never the old state without what came after it
