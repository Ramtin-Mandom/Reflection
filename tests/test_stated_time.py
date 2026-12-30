"""When a feeling was felt, read from the user's own words (app/stated_time.py). Synthetic sentences; the message is of
Wednesday 20 May 2026."""
import pytest

from app import stated_time

DAY = "2026-05-20"


def read(text, word, time="20:00", day=DAY, **kw):
    s = stated_time.read(text, text.index(word), day, time, **kw)
    return s and (s.day, s.end_day, s.time, s.words, s.certain)


@pytest.mark.parametrize("text, word, expected", [
    ("At 8 am I felt anxious.", "anxious", (DAY, None, "08:00", "", True)),
    ("I felt calm at 14:30.", "calm", (DAY, None, "14:30", "", True)),
    ("At about 9 a.m. I felt calm.", "calm", (DAY, None, "09:00", "At about 9 a.m.", True)),
    ("By noon I was irritable.", "irritable", (DAY, None, "12:00", "By noon", True)),
    ("Around midnight I started feeling better.", "better", (DAY, None, "00:00", "Around midnight", True)),
    ("I was anxious between 2 and 4 pm.", "anxious", (DAY, None, "14:00", "between 2 and 4 pm", True)),
    ("I was tense from 11 to 1 pm.", "tense", (DAY, None, "11:00", "from 11 to 1 pm", True)),
    ("I felt terrible earlier.", "terrible", (DAY, None, None, "earlier", True)),
    ("Right now I feel relieved.", "relieved", (DAY, None, "20:00", "", True)),
    ("Two hours ago I felt sad.", "sad", (DAY, None, "18:00", "Two hours ago", True)),
    ("Yesterday evening I felt much better.", "better", ("2026-05-19", None, None, "Yesterday evening", True)),
    ("Last Friday I felt overwhelmed.", "overwhelmed", ("2026-05-15", None, None, "Last Friday", True)),
    ("Last week I felt sad.", "sad", ("2026-05-11", "2026-05-17", None, "", True)),
    ("On 3 December I felt sad.", "sad", ("2025-12-03", None, None, "", True)),                 # the last one, not the next
    ("Two days ago at noon I felt sad.", "sad", ("2026-05-18", None, "12:00", "", True)),
    ("At half past 8 am I felt sad.", "sad", (DAY, None, "08:30", "", True)),
    ("At a quarter to one pm I felt sad.", "sad", (DAY, None, "12:45", "", True)),
    ("At quarter past eight I felt sad.", "sad", (DAY, None, None, "At quarter past eight", False)),
    ("I was scared until 3 am last night.", "scared", (DAY, None, "03:00", "until 3 am last night", True)),
    ("I woke up at 4 am and felt scared.", "scared", (DAY, None, "04:00", "", True)),
    ("I've been sad since yesterday.", "sad", ("2026-05-19", DAY, None, "since yesterday", True))])
def test_what_the_words_say(text, word, expected):
    assert read(text, word) == expected


def test_each_feeling_gets_its_own_time():
    text = "I felt hopeless this morning but optimistic by 6 pm."
    assert read(text, "hopeless")[2:4] == (None, "this morning") and read(text, "optimistic")[2:4] == ("18:00", "by 6 pm")
    text = "Yesterday I felt sad but calm by 6 pm."
    assert read(text, "sad")[:3] == ("2026-05-19", None, None) and read(text, "calm")[:3] == ("2026-05-19", None, "18:00")
    text = "I felt sad and lonely at 8 a.m. today."
    assert read(text, "sad") == read(text, "lonely") == (DAY, None, "08:00", "", True)
    text = "When I got home at 6 pm I felt sad, by 9 pm I was calm."
    assert read(text, "sad", "23:00") is None and read(text, "calm", "23:00")[2] == "21:00"


@pytest.mark.parametrize("text, word", [
    ("I felt anxious about the meeting at 3 pm.", "anxious"), ("I am sad about yesterday.", "sad"), ("I feel sad.", "sad"),
    ("Last year I felt sad every evening.", "sad"), ("At 16 I felt lonely.", "lonely"), ("That evening I felt sad.", "sad"),
    ("I felt nervous at first.", "nervous"), ("My train at 7 am made me nervous.", "nervous"),
    ("Tomorrow at 9 am I will be nervous.", "nervous"), ("I felt sad this morning but was calm.", "calm"), ("On Sundays I felt sad in the evening.", "sad")])
def test_times_of_other_things_habits_and_ages_are_not_used(text, word):
    assert read(text, word) is None


def test_what_is_unclear_or_ahead_is_not_decided():
    assert read("At 8 I felt lonely.", "lonely") == (DAY, None, None, "At 8", False)            # morning or evening?
    assert read("At 8 I felt lonely.", "lonely", "10:15") == (DAY, None, "08:00", "", True)     # it can only be the morning
    assert read("At 11:00 I felt lonely.", "lonely", "15:00") == (DAY, None, "11:00", "", True)  # the evening is still ahead
    assert read("At 4 I felt lonely.", "lonely", "15:30")[4] is False                            # ... but not by much
    assert read("At 8 I felt lonely.", "lonely", same_day=False) is None                         # perhaps an age
    assert read("I felt sad at 11 pm.", "sad") == (DAY, None, None, "at 11 pm", False)


def test_days_change_at_local_midnight():
    assert read("Yesterday evening I felt sad.", "sad", "00:20")[0] == "2026-05-19"
    assert read("At 11 pm I felt sad.", "sad", "00:20")[:3] == ("2026-05-19", None, "23:00")
    assert read("This evening I felt sad.", "sad", "00:20")[0] == "2026-05-19"
    assert read("Yesterday around midnight I felt sad.", "sad")[:3] == (DAY, None, "00:00")
    assert read("Yesterday I felt sad.", "sad", day="2026-03-01")[0] == "2026-02-28"


def test_a_time_without_a_day_uses_the_checked_day_of_the_model():
    assert read("It was awful. By noon I was crying.", "crying", model_day="2026-05-17", same_day=False)[:3] == (
        "2026-05-17", None, "12:00")


def test_entries_are_sorted_by_the_part_of_the_day_they_name():
    order = [("", ""), ("", "this morning"), ("09:00", ""), ("12:00", "by noon"), ("", "yesterday evening"), ("", "tonight")]
    assert sorted(reversed(order), key=lambda x: stated_time.sort_time(*x)) == order


def test_today_behind_a_noun_dates_a_feeling_and_another_day_does_not():
    assert read("I was furious about the price of the van today.", "furious") == (DAY, None, None, "", True)
    assert read("I was furious about the talk on Friday.", "furious") is None and read("I was sad about the meeting at 3 pm.", "sad") is None
