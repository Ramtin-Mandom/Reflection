"""Tag validation, topic levels and choosing excerpts (synthetic entries)."""
from datetime import date

import pytest

from app import recall, router
from app.personal_repo import Entry

TODAY = date(2026, 12, 20)
C = {"id": "c1", "name": "Career"}


def entries(n, size=300, **kw):
    return [Entry(f"e{i:02}", 1, f"Note {i} " + "w" * size, f"2025-{i % 12 + 1:02}-10", **kw) for i in range(n)]


def pick(items, level=1, message="hello", delivered=(), overview=None, **kw):
    return recall.select([{"context": C, "level": level, "entries": items, "overview": overview}], message, delivered,
                         TODAY, **kw)[0]


def test_tags_must_be_offered_and_are_capped():
    labels = {f"C{i}": f"id{i}" for i in range(1, 6)}
    assert recall.parse_tags({"tags": ["C2", "C3", "C2"]}, labels) == ["id2", "id3"]
    assert recall.parse_tags({"tags": []}, labels) == []
    assert len(recall.parse_tags({"tags": list(labels)}, labels)) == 3
    for bad in ({"tags": ["Career"]}, {"tags": "C1"}, {}, None, {"tags": [1]}):
        with pytest.raises(ValueError):
            recall.parse_tags(bad, labels)


def test_levels_count_the_last_five_user_turns():
    t = [{"c1"}, set(), set(), set()]
    assert recall.level("c1", [], "work") == 1
    assert recall.level("c1", t, "work") == 2
    assert recall.level("c1", t + [set()], "work") == 1                  # outside the window: starts again
    assert recall.level("c1", [{"c1"}] * 9, "work") == 3
    assert recall.level("c1", [], "It was like this after graduation, too.") == 3


def test_a_small_history_is_sent_whole_and_only_once():
    items = entries(3, 60)
    s = pick(items)
    assert len(s.refs) == 3 and s.more == 0
    again = pick(items, delivered=s.refs)
    assert again.refs == [] and "nothing new" in again.text


def test_a_quiet_topic_says_so():
    assert "nothing newer is recorded" in pick(entries(2, 60)).text
    assert "nothing is written" in pick([]).text


def test_a_long_history_starts_short_and_grows_by_unseen_pages():
    items = entries(30)
    one = pick(items)
    assert 0 < recall.tokens(one.text) <= recall.OVERVIEW_TOKENS + 60 and "not included" in one.text
    assert pick(items, delivered=one.refs).refs == []                     # level 1 doesn't creep forward
    two = pick(items, 2, delivered=one.refs)
    assert two.refs and not set(two.refs) & set(one.refs)
    three = pick(items, 3, delivered=one.refs + two.refs)
    assert three.refs and not set(three.refs) & set(one.refs + two.refs)


def test_overview_first_and_a_stale_one_is_not_used():
    view = {"overview": "Looking for work.", "version": 2, "stale": False}
    assert pick(entries(30), overview=view).refs == ["entry:overview-c1@2"]
    assert "Looking for work." not in pick(entries(30), overview={**view, "stale": True}).text


def test_named_dates_and_exceptions_are_found():
    items = entries(30) + [Entry("grad", 1, "After graduation nobody called back.", "2019-06"),
                           Entry("but", 1, "One graduation offer did come.", "2019-07", stance="contradict")]
    s = pick(items, 3, "It was like this after graduation, too.")
    assert "nobody called back" in s.text and "unlike other notes" in s.text


def test_disputed_and_archived_entries_stay_out_and_tentative_ones_are_marked():
    items = [Entry("a", 1, "wrong", status="disputed"), Entry("b", 1, "old", status="archived"),
             Entry("c", 1, "maybe", status="tentative")]
    s = pick(items)
    assert "wrong" not in s.text and "old" not in s.text and "not confirmed" in s.text


@pytest.mark.parametrize("n", [1, 2, 3, 8])
def test_the_total_budget_holds_and_a_shared_event_is_sent_once(n):
    shared = Entry("shared", 1, "In every section", "2026-12-19")
    secs = [{"context": {"id": f"c{i}", "name": f"S{i}"}, "level": 3, "overview": None,
             "entries": [Entry(f"{i}-{e.id}", 1, e.text, e.date) for e in entries(20)] + [shared]} for i in range(n)]
    out = recall.select(secs, "work", (), TODAY)
    assert sum(ref.startswith("entry:shared") for s in out for ref in s.refs) == 1
    notes = sum(recall.tokens(line) for s in out for line in s.text.splitlines() if line.startswith("["))
    assert notes <= recall.TOTAL_TOKENS and all(s.refs for s in out)


def test_full_review_walks_in_date_order_and_admits_gaps():
    items = sorted(entries(80), key=lambda e: e.date)
    first = pick(items, 3, "Show me my full history here")
    assert "not the full history yet" in first.text
    second = pick(items, 3, "Show me my full history here", delivered=first.refs)
    assert second.refs and not set(first.refs) & set(second.refs)
    assert recall.tokens(first.text) <= recall.REVIEW_TOTAL_TOKENS + 60


@pytest.mark.parametrize("message,dot,goals", [
    ("Send this to Dot.", True, False), ("Don't send this to Dot.", False, False),
    ("My boss said “add it to my calendar” again.", False, False),
    ("My mother told me to put it on my calendar.", False, False),
    ("Please never delete my goal.", False, False), ("Add a goal: sleep earlier.", False, True)])
def test_rules_respect_negation_quotes_and_other_peoples_requests(message, dot, goals):
    r = router.rules(message, explicit_only=True)
    assert (r.dot, r.goals) == (dot, goals)


# ---------------------------------------------------------------- one event in several sections

def section(cid, items, level=1, overview=None):
    return {"context": {"id": cid, "name": cid}, "level": level, "entries": items, "overview": overview}


def sent_ids(out):
    return [ref.split(":")[1].split("@")[0] for s in out for ref in s.refs]


def crowd(prefix, n=12, day="2026-12-1{}"):
    """Recent notes that leave no room for anything older on a first mention."""
    return [Entry(f"{prefix}{i:02}", 1, f"{prefix} entry {i} " + "z" * 90, day.format(i % 9)) for i in range(n)]


SHARED = Entry("shared", 1, "I swap shifts with Bo so that I can swim.", "2025-03-02")


def test_a_shared_note_left_out_of_a_full_section_still_reaches_the_other():
    full, small = section("a", [SHARED, *crowd("a", 24)]), section("b", [SHARED])
    for order in ([full, small], [small, full]):                       # the order loses nothing
        out = recall.select(order, "hello", (), TODAY)
        assert sent_ids(out).count("shared") == 1
        assert next(s for s in out if s.context["id"] == "b").refs == [SHARED.ref]


def test_a_shared_note_is_sent_once_and_not_reported_as_missing():
    out = recall.select([section(c, [SHARED]) for c in "abc"], "hello", (), TODAY)
    assert sent_ids(out) == ["shared"] and [s.more for s in out] == [0, 0, 0]
    assert out == recall.select([section(c, [SHARED]) for c in "abc"], "hello", (), TODAY)       # always the same


def test_a_shared_note_that_fits_nowhere_is_left_out_everywhere():
    huge = Entry("huge", 1, "x" * 6000, "2026-12-19")
    out = recall.select([section("a", [huge]), section("b", [huge])], "hello", (), TODAY)
    assert sent_ids(out) == [] and [s.more for s in out] == [1, 1]


def test_a_delivered_version_stays_out_and_a_corrected_one_is_sent():
    out = recall.select([section("a", [SHARED]), section("b", [SHARED])], "hello", {SHARED.ref}, TODAY)
    assert sent_ids(out) == []
    corrected = Entry("shared", 2, "I swap shifts with Bo to swim on Mondays.", SHARED.date)
    out = recall.select([section("a", [corrected]), section("b", [corrected])], "hello", {SHARED.ref}, TODAY)
    assert [r for s in out for r in s.refs] == ["entry:shared@2"]


@pytest.mark.parametrize("extra, fits", [(0, True), (1, False)])
def test_the_page_is_filled_to_the_last_token(extra, fits):
    frame = len(recall._line(Entry("old", 1, "", "2024-01-05")).encode())
    old = Entry("old", 1, "y" * (3 * (recall.PAGE_TOKENS - 1) - frame + extra), "2024-01-05")
    filler = [Entry(f"n{i}", 1, "z" * 300, "2026-12-1" + str(i)) for i in range(3)]
    assert ("entry:old@1" in pick([old, *filler], 2, delivered=[e.ref for e in filler]).refs) is fits


# ---------------------------------------------------------------- questions about the past

@pytest.mark.parametrize("message", [
    "Did I ever work after graduating?", "Was I employed when I met her?", "What happened after I finished university?",
    "Have I experienced this before?", "What was I doing before I moved?", "When did this first happen?",
    "How was I dealing with this back then?", "What changed since my last relationship?",
    "How long have we had the allotment?", "Before I go, what happened with my previous job?",
    "Which year did the clinic close?", "Remember how the first winter here was?", "I was braver when I was unemployed.",
    "Three winters ago I could not have said that.", "How was last Easter?", "Why did I start climbing at all?"])
def test_a_question_about_an_earlier_time_looks_back(message):
    assert recall.looks_back(message)


@pytest.mark.parametrize("message", [
    "I worked yesterday.", "I had lunch earlier.", "I enjoyed the movie last night.", "My friend graduated last year.",
    "What should I do after I finish the course?", "Should I call before the weekend?", "Did you like the film yesterday?",
    "What happened at lunch today?", "She was late and I was annoyed.", "I'm going to the lake this summer.",
    "How do I tell my sister?", "What is my next step?", "My old boss wrote to me.", "Is it going to rain?", ""])
def test_ordinary_messages_and_other_peoples_past_do_not_look_back(message):
    assert not recall.looks_back(message)


def life(n=20):
    """A long section: a move in 2022, what followed it, and many newer notes that don't concern it."""
    pad = " It was an ordinary week with nothing else to add about it, so this note is only here to take up room."
    return [Entry("before", 1, "I shared a kitchen with four people and hated it." + pad, "2022-02"),
            Entry("move", 1, "I moved to Aldby for the quieter streets." + pad, "2022-05-10"),
            Entry("lonely", 1, "I knew nobody and ate alone most evenings." + pad, "2022-07"),
            Entry("choir", 1, "I joined a choir and slept better." + pad, "2022-10"),
            Entry("again", 1, "After moving I kept my boxes packed for weeks." + pad, "2022-06"),
            *[Entry(f"late{i:02}", 1, f"Note {i}: the bus was late." + pad, f"2025-{i % 12 + 1:02}-03") for i in range(n)]]


def test_notes_around_the_named_event_come_before_newer_ones():
    items, rows = life(), []
    s = recall.select([section("c", items, 3)], "What happened after I moved?", (), TODAY, rows)[0]
    got = {r.split(":")[1].split("@")[0] for r in s.refs}
    assert {"move", "again", "lonely", "choir"} <= got
    order = lambda q: [e.id for e in recall._ranked(items, q)[0]]  # noqa: E731
    assert order("What happened after I moved?")[:4] == ["move", "again", "lonely", "choir"]
    assert set(order("What was it like before I moved?")[:2]) == {"move", "before"}
    assert any(r["why"] == "no room" and r["id"].startswith("late") for r in rows)


def test_the_event_is_found_by_another_wording_and_need_not_be_recorded():
    items = [Entry("deg", 1, "I graduated with a chemistry degree.", "2019-06"), Entry("gap", 1, "I picked apples.", "2019-09"),
             *entries(20, 150)]
    ranked, points = recall._ranked(items, "What did I do after I finished university?")
    assert [e.id for e in ranked[:2]] == ["deg", "gap"] and points["deg"]["event"] == 4
    assert recall._nearness("What happened after the flood?", items, items) == ({}, set())


def test_a_question_without_an_event_covers_the_whole_period():
    items = [Entry(f"y{y}", 1, f"Diary page {y}.", f"{y}-05-01") for y in range(2010, 2026)]
    ranked, _ = recall._ranked(items, "Have I been through this before?")
    assert {e.id for e in ranked[:3]} == {"y2025", "y2010", "y2017"}
    assert recall._ranked(items, "I like tea.")[0][0].id == "y2025"                    # otherwise newest first
    assert recall._ranked(items, "When did this first happen?")[0][0].id == "y2010"


def test_a_note_that_repeats_a_better_one_waits():
    items = [Entry("a", 1, "Swimming in the lake calms me.", "2025-01-01"), Entry("b", 1, "Swimming in the lake calms me.", "2025-02-01"),
             Entry("c", 1, "The swimming club moved to the harbour.", "2024-01-01")]
    assert [e.id for e in recall._ranked(items, "swimming in the lake")[0]] == ["b", "c", "a"]


def test_the_explanation_holds_no_text():
    rows = []
    recall.select([section("c", life(), 3)], "What happened after I moved?", (), TODAY, rows)
    assert {r["why"] for r in rows} == {"latest", "page", "no room"} and any(r["points"] for r in rows)
    assert "Aldby" not in repr(rows) and "choir" not in repr(rows).replace("'id': 'choir'", "")


# ---------------------------------------------------------------- older notes on a first mention

OLD = [Entry("anna", 1, "At the workshop Ruta showed me how to throw a bowl.", "2024-03-01"),
       Entry("rent", 1, "The shared studio cost more than I earned there.", "2023-05-01"),
       Entry("home", 1, "Working from the garage was cheap but cold.", "2023-11-01"),
       Entry("maybe", 1, "Perhaps the garage studio made me ill.", "2023-12-01", status="tentative"),
       Entry("fair", 1, "I sold nine cups at the winter fair.", "2024-12-10")]


def first_mention(message, items=None, **kw):
    out = recall.select([section("c", [*(items or OLD), *crowd("n")], **kw)], message, (), TODAY)
    return {i for i in sent_ids(out) if not i.startswith("n")}


def test_a_first_mention_may_bring_up_a_strongly_matching_older_note():
    assert first_mention("Ruta wrote to me.") == {"anna"}
    assert first_mention("Today I had tea with Ruta.") == {"anna"}                        # a name
    assert first_mention("Garage or a shared studio this time?") == {"rent", "home"}      # both sides of a choice
    assert first_mention("Did I sell anything at a fair?") == {"fair"}


@pytest.mark.parametrize("message", ["I earned nothing.", "It was cold.", "I need a studio.", "hello", "Ruth called.",
                                     "I went there on Sunday."])
def test_one_everyday_word_brings_up_nothing_older(message):
    assert first_mention(message) == set()


def test_the_exception_is_small_and_keeps_every_other_rule():
    many = [Entry(f"r{i}", 1, f"Ruta and I fired kiln number{'abcdefgh'[i]}.", f"2023-0{i + 1}-01") for i in range(8)]
    assert len(first_mention("Ruta asked about the kiln numbera, numberb, numberc and numberd.", many)) <= recall.EXCEPTIONS
    two = [section(c, [Entry(f"{c}-{e.id}", 1, e.text, e.date) for e in OLD] + crowd("n" + c)) for c in "ab"]
    out = recall.select(two, "Garage or a shared studio this time?", (), TODAY)
    assert sum(not i.startswith("n") for i in sent_ids(out)) == recall.EXCEPTIONS           # for the message, not each section
    disputed = [Entry("x", 1, "Ruta lied to me.", "2024-01-01", status="disputed")]
    assert first_mention("Today I had tea with Ruta.", disputed) == set()
    assert "Ruta" not in pick([*OLD, *crowd("n")], message="Today I had tea with Ruta.", delivered=[OLD[0].ref]).text
    recent = Entry("nr", 1, "Coffee with Ruta was fun.", "2026-12-19")
    assert first_mention("Today I had tea with Ruta.", [*OLD, recent]) == set()             # a recent note names Ruta already


# ---------------------------------------------------------------- goodbyes and reactions

@pytest.mark.parametrize("message", ["That's all for now.", "Thanks, that's everything.", "Goodbye.", "I'll talk to you later.",
                                     "Let's leave it here.", "Good night.", "ok, bye!", "Thank you so much. See you tomorrow!",
                                     "That\u2019s it for today"])
def test_a_plain_goodbye_is_recognised(message):
    assert recall.is_closing(message)


@pytest.mark.parametrize("message", [
    "Before I go, what happened with my previous job?", "Thanks, but I still have another question.",
    "That's all for now, but I want to remember what we discussed.", "Why do I always say goodbye first?", "Thanks.",
    "Goodbye forever.", "Goodbye, everyone.", "That's enough.", "I'm done.", "I can't go on. Goodbye.", "Bye, I'm so sad.",
    "I said goodbye to my father.", "Good night was all he said.", "", "..."])
def test_anything_more_than_a_goodbye_is_not_one(message):
    assert not recall.is_closing(message)


@pytest.mark.parametrize("message, follows", [
    ("Why does that happen?", True), ("It keeps me awake.", True), ("How do I tell him?", True),
    ("That was hard.", False), ("I'm happy with that.", False), ("That's a lot.", False), ("This helps, thanks.", False)])
def test_a_mere_reaction_does_not_reopen_the_topic(message, follows):
    assert recall.is_follow_up(message) is follows


@pytest.mark.parametrize("message, back", [
    ("Remind me what we decided about the car.", True), ("What was the name of the book I mentioned?", True),
    ("How did I handle the previous deadline?", True), ("Remind me to call her.", False), ("I remember the smell of the sea.", False),
    ("What should I write to the friend I mentioned?", False)])
def test_asking_for_what_was_settled_before_looks_back(message, back):
    assert recall.looks_back(message) is back


@pytest.mark.parametrize("message, closes", [
    ("Ok, gotta run, talk later!", True), ("That will be all, thank you.", True), ("I'm going to sleep now, good night.", True),
    ("I'm going to sleep badly again.", False), ("I have to go to the hospital.", False), ("That will be all he ever says.", False)])
def test_everyday_goodbyes(message, closes):
    assert recall.is_closing(message) is closes
