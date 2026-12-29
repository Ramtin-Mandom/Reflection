"""Repeated facts, several facts of one happening, the feeling about it, separate occasions, support for a pattern and an
exception to it. The people and wordings are not those of the benchmark."""
import pytest

from app import events, personal_repo, recall
from app import session_extract as ex
from app.personal_repo import Entry
from fakes import end_session, observe, seen
from test_continuity import World

T = "2026-05-04"


def note(text, turn="t1", at=0, date=T, category="life_event", **kw):
    return {"key": f"{turn}:{at}", "text": text, "date": date, "category": category, "turn_id": turn, "start": at, "end": at + len(text),
            "context_ids": ["c"], "label": "", "feeling": events.only_a_feeling(text), **kw}


@pytest.mark.parametrize("a, b, same", [
    ("I sold the old piano to Greta.", "I sold my old piano to Greta on Monday.", True),
    ("I practised for fifteen minutes with the metronome.", "I practised a quarter of an hour with the metronome.", True),
    ("I sold the piano to Greta.", "I sold the piano to Oskar.", False),                    # another person
    ("I sold the piano for 300 euros.", "I sold the piano for 400 euros.", False),          # another number
    ("I told Greta about the piano.", "Greta told me about the piano.", False),            # somebody else acted
    ("I sold the piano to Greta.", "I didn't sell the piano to Greta.", False),
    ("I will sell the piano to Greta.", "I sell the piano to Greta.", False),               # a plan is not the deed
    ("I sold the piano to Greta and felt relieved.", "I sold the piano to Greta and felt sad.", False)])
def test_the_same_fact_and_what_only_looks_like_it(a, b, same):
    assert events.same_fact({"text": a, "date": T}, {"text": b, "date": T}) is same


def test_the_same_words_on_another_day_are_another_occasion():
    a, b = {"text": "I swam a mile in the lake.", "date": "2026-05-04"}, {"text": "I swam a mile in the lake.", "date": "2026-05-06"}
    assert not events.same_fact(a, b)
    assert not events.repeats(a, {"text": b["text"], "event_date": b["date"]}) and events.repeats(a, {"text": a["text"], "event_date": T})


def test_a_repeated_fact_is_one_note_with_both_places():
    out = events.arrange([note("I sold the piano to Greta."), note("I sold the old piano to Greta.", at=60, context_ids=["d"])],
                         {"t1": "x" * 100})
    assert len(out) == 1 and out[0]["text"] == "I sold the old piano to Greta." and out[0]["also"] == [("t1", 0, 26)]
    assert set(out[0]["context_ids"]) == {"c", "d"} and "event" not in out[0]


def test_a_happening_and_the_feeling_about_it_stay_two_notes_of_one_event():
    text = "I played at the wedding of my cousin. I felt light afterwards. My landlord raised the rent."
    a, b, c = text.split(". ")
    out = events.arrange([note(a, at=0), note(b, at=text.index(b)), note(c, at=text.index(c))], {"t1": text})
    assert [o.get("event") for o in out] == ["e1", "e1", None] and [o["text"] for o in out] == [a, b, c]


def test_feelings_at_different_times_and_the_same_person_are_no_event():
    text = "I felt calm this morning. By noon I was sad. I met Greta for lunch. Greta lost her keys."
    parts = [p.strip(". ") for p in text.split(". ")]
    out = events.arrange([note(p, at=text.index(p)) for p in parts], {"t1": text})
    assert len(out) == 4 and not any(o.get("event") for o in out)


def test_the_label_of_the_sub_agent_counts_only_for_one_day():
    a, b = note("I ran the race.", label="a"), note("The medal was lost.", at=40, label="a")
    assert [o.get("event") for o in events.arrange([dict(a), dict(b)], {"t1": "x" * 90})] == ["e1", "e1"]
    out = events.arrange([dict(a), {**b, "date": "2026-05-01"}], {"t1": "x" * 90})
    assert not any(o.get("event") for o in out)


def test_the_background_shows_one_happening_once_and_says_so():
    rows = [Entry("a" * 32, 1, "I played at the wedding.", T, event="k/e1"), Entry("b" * 32, 1, "I paid the rent.", T),
            Entry("c" * 32, 1, "I felt light.", T, event="k/e1"), Entry("d" * 32, 1, "I paid  the rent.", T)]
    got = recall.select([{"context": {"id": "c", "name": "C", "version": 1}, "level": 1, "entries": rows, "overview": None}], "hello")[0]
    lines = got.text.split("\n")
    assert "[4 May 2026, same event as #aaaaaaa · #ccccccc] I felt light." in lines
    at = [n for n, x in enumerate(lines) if "wedding" in x or "light" in x]
    assert at[1] - at[0] == 1 and got.text.count("paid") == 1


def test_a_method_told_in_other_words_is_offered_for_comparison():
    old = {"id": "x", "text": "I set the oven clock for ten minutes and only tidied one shelf.", "status": "confirmed", "context_ids": ["c"],
           "category": "strategy"}
    new = note("Clearing a single shelf got me out of the slump again.", category="strategy")
    assert [o["id"] for o, _ in ex.candidates(new, [old])] == ["x"]
    assert not ex.candidates({**new, "category": "life_event", "text": "I bought a shelf."}, [{**old, "category": None}])


# ---------------------------------------------------------------- stored, corrected, undone, exported

@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.ctl.shutdown()


def rows(w):
    return {o["text"]: o for o in personal_repo.observations_in(w.ctl.store, w.ids.values())}


@pytest.mark.integration
def test_an_event_is_stored_corrected_exported_and_undone_as_a_whole(world):
    ctl, message = world.ctl, "I handed the keys back to the landlord. I felt relieved."
    sid = world.past(message, "Flat", "I handed the keys back to the landlord.", "I felt relieved.")
    first, second = rows(world).values()
    history = personal_repo.history(ctl.store, ctl.context(world.ids["Flat"]))
    assert len({e.event for e in history}) == 1 and history[0].event
    assert len({o["event"] for o in personal_repo.collect(ctl.store)["observations"]}) == 1
    ctl.correct_observation(first["id"], text="I handed one key back to the landlord.")
    history = personal_repo.history(ctl.store, ctl.context(world.ids["Flat"]))
    assert len(history) == 2 and len({e.event for e in history}) == 1
    ctl.undo_commit(sid)                                    # the corrected note is the user's by now
    assert set(rows(world)) == {"I handed one key back to the landlord."}


@pytest.mark.integration
def test_a_feeling_in_mental_state_is_not_reachable_from_the_event(world):
    world.past("I handed the keys back to the landlord. I felt relieved.", "Flat", "I handed the keys back to the landlord.")
    world.ctl.add_check_in(emotions=["Relieved"], words="Quiet flat, secret detail.")
    world.open()
    assert "secret detail" not in world.ask("What did we decide last time about the landlord?")


@pytest.mark.integration
def test_telling_the_same_again_later_adds_a_source_not_a_note(world):
    world.past("I handed the keys back to the landlord today.", "Flat", "I handed the keys back to the landlord today.")
    world.past("I handed the keys back to the landlord.", "Flat")
    assert len(rows(world)) == 1
    oid = next(iter(rows(world).values()))["id"]
    count = world.ctl.store.execute("SELECT COUNT(*) FROM personal_evidence WHERE record_id = ?", (oid,)).fetchone()[0]
    assert count == 2


@pytest.mark.integration
@pytest.mark.parametrize("action, stance", [("support", "support"), ("contradict", "contradict")])
def test_support_and_exception_join_the_pattern_as_notes_of_their_own(world, action, stance):
    ctl = world.ctl
    old = ctl.add_observation([world.ids["Pottery"]], "I wedge clay for ten minutes and then the work flows.", "2026-01-10")
    item = personal_repo.add_item(ctl.store, "strategy", "Wedging first", [world.ids["Pottery"]])
    with ctl.store:
        personal_repo.assign_item(ctl.store, old, item)
    world.open("Pottery")
    text = "Wedging clay first helped again." if action == "support" else "Wedging clay did nothing for me."
    world.helper.found = {"observations": observe(seen(text, "Pottery", category="strategy")),
                          "compare": lambda r: {"decisions": [{"new_id": "N1", "action": action, "earlier_id": "E1"}]}}
    world.ask(text)
    end_session(ctl, more=("compare",))
    new = rows(world)[text]
    assert len(rows(world)) == 2 and new["item_id"] == item and new["stance"] == stance


def test_telling_somebody_is_another_fact_than_deciding_it():
    decided, told = "I decided that Colin runs the Monday meeting from January.", "I told Colin that he runs the Monday meeting from January."
    assert not events.within(told, decided)
    assert events.within("I told Tom that Sunday evenings are mine.", "I said to Tom that Sunday evenings are mine from now on.")
