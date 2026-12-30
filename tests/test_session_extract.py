"""What the sub-agent is asked at End session and what of its answers may be kept (app/session_extract.py). Pure
functions and synthetic text only."""
import json
from datetime import datetime

import pytest

from app import clock
from app import session_extract as ex

CONTEXTS = [{"id": "c-work", "name": "Career"}, {"id": "c-love", "name": "Relationships"}]
GOALS = [{"goal": {"id": "g", "text": "Pass the statistics exam"},
          "milestones": [{"id": "m-book", "title": "Book the exam", "status": "open"},
                         {"id": "m-mock", "title": "Do a mock test", "status": "met"}]}]


def turn(seq, text, role="user", **kw):
    return {"id": f"t{seq}", "seq": seq, "role": role, "text": text, "created_utc": "2026-05-20T12:00:00+00:00", **kw}


def frozen(*texts, role="user"):
    return ex.freeze([turn(i, t, role) for i, t in enumerate(texts, start=1)], CONTEXTS, GOALS)


def observed(text, quote=None, f=None, **kw):
    item = {"source": "T1", "quote": quote or text, "text": text, "title": "", "category": "life_event",
            "sections": ["C1"], "time": "now", "date": "", "origin": "reported", **kw}
    found, dropped = ex.parse_observations({"observations": [item]}, f or frozen(text))
    return found[0] if found else dropped.rejected


def felt(text, quote=None, **kw):
    item = {"source": "T1", "quote": quote or text, "feelings": ["sad"], "about": "me", "time": "now", "date": "",
            "certain": True, **kw}
    found, dropped = ex.parse_feelings({"reports": [item]}, frozen(text))
    return found[0] if found else dropped.rejected


# ---------------------------------------------------------------- the requests

def test_requests_hold_only_what_their_job_needs():
    f = ex.freeze([turn(1, "I booked the exam."), turn(2, "Well done.", "assistant"), turn(3, "I feel calm.", "journal")],
                  CONTEXTS, GOALS)
    summary, observe, feelings = (json.loads(r(f)) for r in (ex.summary_request, ex.observe_request, ex.feelings_request))
    assert [m["speaker"] for m in summary["conversation"]] == ["user", "assistant", "user"]
    assert summary["goals"][0]["milestones"][0] == {"id": "M1", "title": "Book the exam", "status": "open"}
    assert observe["sections"] == {"C1": "Career", "C2": "Relationships"} and "goals" not in observe
    assert [(m["id"], m["date"], m["text"]) for m in feelings["messages"]] == [("T3", "2026-05-20", "I feel calm.")]
    assert set(feelings) == {"now", "messages"} and "speaker" not in feelings["messages"][0]


def test_a_long_session_keeps_the_newest_messages_and_says_how_many_are_missing():
    f = ex.freeze([turn(i, "x" * 20000) for i in range(1, 6)], [], [])
    assert [t["label"] for t in f.turns] == ["T4", "T5"] and f.omitted == 3
    assert len(ex.freeze([turn(1, "x" * 90000)], [], []).turns) == 1            # one long message still counts


# ---------------------------------------------------------------- summary

def test_summary_keeps_known_goals_and_open_milestones():
    data = {"summary": "You booked it.\n\nYou felt  relieved.", "topics": ["The exam", 5, " "], "goals": [
        {"goal": "g1", "note": "I booked it.", "met": ["M1", "M2", "M9"]}, {"goal": "C1", "note": "x", "met": []}, "x"]}
    out = ex.parse_summary(data, frozen("I booked the exam."))
    assert out["summary"] == "You booked it.\n\nYou felt relieved." and out["log"]["topics"] == ["The exam"]
    assert out["goals"] == [{"goal_id": "g", "name": "Pass the statistics exam", "note": "I booked it.",
                             "met": ["m-book"]}]


@pytest.mark.parametrize("data", [None, [], {}, {"summary": 3}, {"summary": "  "}])
def test_an_unusable_summary_raises(data):
    with pytest.raises(ex.ExtractError):
        ex.parse_summary(data, frozen("Hi"))


# ---------------------------------------------------------------- observations

def test_an_observation_needs_the_users_exact_words():
    o = observed("I had a second interview at the lab.")                         # when it was, nobody said
    assert (o["origin"], o["status"], o["date"], o["context_ids"]) == ("user_statement", "confirmed", "", ["c-work"])
    assert o["turn_id"] == "t1" and (o["start"], o["end"]) == (0, 36)
    assert observed("I had an interview.", "I had two interviews.", frozen("I had an interview.")) == 1
    assert observed("I had an interview.", source="T9") == 1
    assert observed("You have an interview.", f=frozen("You have an interview.", role="assistant")) == 1
    assert observed("I had an interview.", sections=["C7"]) == 1
    assert observed("I had an interview.", category="diagnosis") == 1


def test_typographic_quotes_and_line_breaks_still_match():
    f = frozen("I can’t enter\na relationship now.")
    assert observed("I can't enter a relationship now.", "I can't enter a relationship now.", f)["start"] == 0


def test_a_reading_stays_unconfirmed():
    text = "I stopped calling people after I lost the job."
    assert observed(text, origin="interpretation")["status"] == "tentative"
    o = observed("Losing work made me withdraw socially from friendships.", text, frozen(text))
    assert (o["origin"], o["status"]) == ("model_inference", "tentative")        # claimed as reported, but reworded


@pytest.mark.parametrize("text, kw, date", [
    ("I started the job in May 2024.", {"time": "past", "date": "2024-05"}, "2024-05"),
    ("I started the job last year.", {"time": "past", "date": "2025"}, "2025"),
    ("I once had a job I loved.", {"time": "past", "date": "2019"}, ""),          # the message gives no time
    ("I had no job after graduation.", {"time": "now"}, ""),                      # called present, but it is about then
    ("I start in 2031.", {"time": "past", "date": "2031"}, ""),                   # not in the future
    ("I started the job in May.", {"time": "past", "date": "spring"}, ""),
])
def test_a_date_is_kept_only_when_the_message_supports_it(text, kw, date):
    assert observed(text, **kw)["date"] == date


def test_a_day_is_not_a_trait():
    assert observed("I am useless today.", category="belief")["category"] == "life_event"
    assert observed("I value honesty more than money.", category="value")["category"] == "value"


def test_quotations_and_danger_stay_out_of_the_sections():
    quoted = 'My brother wrote "I hate my job" to me.'
    assert observed("I hate my job", "I hate my job", frozen(quoted)) == 1
    assert observed("Some days I want to die.") == 1


def test_one_event_in_two_sections_is_one_observation():
    o = observed("I can't date because I have no job.", sections=["C1", "C2", "C1"])
    assert o["context_ids"] == ["c-work", "c-love"]


# ---------------------------------------------------------------- feelings

def test_the_users_own_present_feeling_is_confirmed():
    e = felt("I feel sad about the move.")
    assert e["status"] == "confirmed" and e["fields"]["day"] == "2026-05-20" and e["fields"]["words"].startswith("I feel")
    assert felt("I feel sad about the move.", certain=False)["status"] == "tentative"
    assert felt("I cried all evening.")["status"] == "tentative"                 # "sad" is not the user's word


@pytest.mark.parametrize("text, quote, kw", [
    ("My sister feels sad.", None, {"about": "someone_else"}),
    ("My sister is sad these days.", None, {}),                                  # mislabelled as the user's own
    ("She said I look sad.", None, {}),
    ("I don't feel sad anymore.", None, {}),
    ('The song goes "I am so sad" and I like it.', "I am so sad", {}),
])
def test_other_peoples_denied_and_quoted_feelings_are_left_out(text, quote, kw):
    assert felt(text, quote, **kw) == 1


def test_a_feeling_without_a_day_is_kept_without_one():
    e = felt("I felt sad once.", time="past", date="2020")                       # nothing says that it was in 2020
    assert e["status"] == "confirmed" and e["fields"]["day"] == "unknown" and e["fields"]["time_text"] == "once"


def test_a_past_period_keeps_its_own_dates():
    f = felt("In January 2025 I felt sad every day.", time="past", date="2025-01")["fields"]
    assert (f["day"], f["end_day"]) == ("2025-01-01", "2025-01-31") and "time" not in f


def test_a_safety_concern_goes_to_the_restricted_field_and_waits_for_the_user():
    e = felt("I feel sad and I want to die.")
    assert e["status"] == "tentative" and e["fields"]["words"] == ""
    assert e["fields"]["safety_text"] == "I feel sad and I want to die." and e["fields"]["safety_when"] == "now"
    past = felt("Last year I wanted to kill myself.", feelings=[], time="past", date="2025")
    assert past["fields"]["safety_when"] == "past" and past["fields"]["day"] == "2025-01-01"


def test_mixed_feelings_stay_two_reports():
    text = "I feel hopeful about the job. I feel sad about leaving."
    items = [{"source": "T1", "quote": q, "feelings": [n], "about": "me", "time": "now", "date": "", "certain": True}
             for q, n in (("I feel hopeful about the job.", "hopeful"), ("I feel sad about leaving.", "sad"))]
    found, _ = ex.parse_feelings({"reports": items}, frozen(text))
    assert [e["fields"]["emotions"] for e in found] == [["Hopeful"], ["Sad"]]


def test_the_chosen_feeling_is_recorded_once_per_change():
    turns = [dict(turn(i, "x"), day="2026-05-20", time=f"1{i}:00", feeling=f)
             for i, f in enumerate(["sad", "sad", "ready", None], start=1)]
    assert [(e["fields"]["emotions"], e["fields"]["time"]) for e in ex.chosen_feelings(turns)] == [
        (["Sad"], "11:00"), (["Ready"], "13:00")]
    assert len(ex.chosen_feelings(turns, before="sad")) == 1


# ---------------------------------------------------------------- the second round

def old(oid, text, day="2024-05-01", contexts=("c-work",), status="confirmed"):
    return {"id": oid, "text": text, "event_date": day, "context_ids": list(contexts), "status": status, "version": 1}


def new(text, day="2026-05-20"):
    return {"key": "k", "text": text, "date": day, "context_ids": ["c-work"], "status": "confirmed", "stance": "support"}


def test_only_similar_notes_of_the_same_section_are_offered():
    n = new("Interviews make me nervous for days.")
    notes = [old("a", "Interviews always make me nervous."), old("b", "I like the canteen."),
             old("c", "Interviews make me nervous.", contexts=("c-love",)),
             old("d", "Interviews make me nervous too.", status="disputed")]
    assert [o["id"] for o, _ in ex.candidates(n, notes)] == ["a"]


def test_decisions_are_bounded():
    def decide(n, action, target="E1", o=None):
        text, labels = ex.compare_request([n], [o or old("a", "Interviews make me nervous.")], {"c-work": "Career"})
        assert json.loads(text)["earlier"][0]["sections"] == ["Career"]
        ex.apply_decisions({"decisions": [{"new_id": "N1", "action": action, "earlier_id": target}]}, labels)
        return n
    n = decide(new("This interview went fine."), "contradict")
    assert n["stance"] == "contradict" and n["with"] == {"id": "a", "version": 1}
    assert "with" not in decide(new("x"), "support", "E9") and "with" not in decide(new("x"), "create")
    assert "with" not in decide(new("I moved to a new flat."), "ignore")                    # not the same thing
    assert "with" not in decide(new("Interviews make me nervous."), "ignore")               # another occasion
    assert decide(new("Interviews make me nervous.", "2024-05-01"), "ignore")["action"] == "ignore"


def test_overviews_must_cite_their_notes_and_stay_short():
    text, labels = ex.overview_request([{"context": {"id": "c-work", "name": "Career"}, "previous": "", "notes": [
        {"id": "k", "text": "I start a new job.", "date": "2026-05-20", "status": "confirmed"}]}])
    assert json.loads(text)["sections"][0]["notes"][0]["id"] == "N1"

    def parse(t, sources):
        return ex.parse_overviews({"overviews": [{"section": "S1", "text": t, "sources": sources}]}, labels)[0]
    assert parse("I start a new job.", ["N1"]) == [{"context_id": "c-work", "text": "I start a new job.",
                                                   "sources": ["k"]}]
    assert parse("I start a new job.", []) == parse("I start.", ["N7"]) == parse("word " * 300, ["N1"]) == []


@pytest.mark.parametrize("text, date", [
    ("Years ago I worked at a bank.", ""), ("A few months ago I left.", ""),        # no date follows from these
    ("Two years ago I worked at a bank.", "2024"), ("3 years ago I left.", "2023"),       # the words count, not the 2024 of the answer
])
def test_a_vague_past_gets_no_date(text, date):
    assert observed(text, time="past", date="2024")["date"] == date


@pytest.mark.parametrize("text, kept", [
    ("I can't stop wanting to hurt myself.", True), ("I don't want to live.", True),
    ("I'm not going to hurt myself.", False), ("I never wanted to kill myself.", False), ("I don't want to die.", False),
])
def test_only_a_plain_denial_silences_a_safety_note(text, kept):
    found = felt(text, feelings=[])
    assert (found != 1) is kept and (not kept or found["status"] == "tentative" and found["fields"]["safety_text"])


# ---------------------------------------------------------------- when a feeling was felt

def felt_all(text, *reports):
    at = datetime(2026, 5, 20, 20).astimezone().isoformat()                  # eight in the evening wherever this runs
    f = ex.freeze([{**turn(1, text), "created_utc": at}], CONTEXTS, GOALS)
    items = [{"source": "T1", "quote": q, "feelings": list(names), "about": "me", "time": "now", "date": "", "certain": True, **kw}
             for q, names, kw in reports]
    return ex.parse_feelings({"reports": items}, f)


def test_a_stated_time_replaces_the_time_of_the_message():
    text = "At 8 am I felt sad. By noon I was irritable, and right now I feel calm."
    found, dropped = felt_all(text, ("I felt sad", ["sad"], {}), ("I was irritable", ["irritable"], {}), ("right now I feel calm", ["calm"], {}))
    assert [(e["fields"].get("time"), e["fields"].get("time_text", "")) for e in found] == [
        ("08:00", ""), ("12:00", "By noon"), ("20:00", "")] and dropped.rejected == 0
    assert all(e["status"] == "confirmed" and not {"energy", "hope", "distress"} & set(e["fields"]) for e in found)


def test_one_report_with_two_times_becomes_two_entries():
    text = "I felt hopeless this morning but optimistic by noon."
    found, dropped = felt_all(text, (text, ["hopeless", "optimistic"], {}))
    assert [(e["fields"]["emotions"], e["fields"].get("time")) for e in found] == [(["Hopeless"], None), (["Optimistic"], "12:00")]
    assert dropped.rejected == 0 and {e["fields"]["words"] for e in found} == {text}
    assert len(felt_all("I felt sad and lonely.", ("I felt sad and lonely", ["sad", "lonely"], {}))[0]) == 1


def test_the_users_words_win_over_the_models_reading():
    text = "Yesterday evening I felt lonely."
    for kw in ({}, {"time": "past", "date": "2026-05-12"}, {"time": "past", "date": ""}):
        fields = felt_all(text, (text, ["lonely"], kw))[0][0]["fields"]
        assert (fields["day"], fields.get("time")) == ("2026-05-19", None)


def test_an_earlier_feeling_without_a_time_gets_none():
    assert "time" not in felt("I felt sad when she called.")["fields"]
    assert felt("I feel sad about it.")["fields"]["time"]
    found, _ = felt_all("At 3 I felt sad.", ("I felt sad", ["sad"], {}))
    assert found[0]["status"] == "tentative" and found[0]["fields"]["time_text"] == "At 3" and "time" not in found[0]["fields"]


@pytest.mark.parametrize("text", ["By noon I was irritable.", "I got nervous.", "It was a miserable day."])
def test_messages_with_such_words_are_offered(text):
    assert ex.feeling_turns(frozen(text))


def overviews(text, notes, day=None):
    """What becomes of an overview of these notes: [(text, date, the day it was told)]."""
    rows = [{"id": f"n{i}", "text": t, "date": d, "status": "confirmed", "told": told} for i, (t, d, told) in enumerate(notes)]
    request, labels = ex.overview_request([{"context": {"id": "c", "name": "Career"}, "previous": "", "notes": rows}])
    out, checks = ex.parse_overviews({"overviews": [{"section": "S1", "text": text, "sources": ["N1"]}]}, labels)
    return json.loads(request)["sections"][0]["notes"], out[0]["text"] if out else None, dict(checks.reasons)


def test_an_overview_request_keeps_the_day_of_an_event_apart_from_the_day_it_was_told():
    dated, open_ = overviews("x", [("I moved the shelf yesterday.", "2026-05-19", "2026-05-20"), ("I sold the desk.", "", "2026-05-20")])[0]
    assert dated["happened"] == "2026-05-19" and "written_down" not in dated
    assert open_["happened"] == "unknown" and open_["written_down"] == "2026-05-20" and not any("date" in n for n in (dated, open_))


@pytest.mark.parametrize("text, kept", [
    ("I moved the shelf on 19 May 2026.", True), ("On May 19 I moved it, and Ada leads us since 1 March.", True), ("I moved the shelf in spring.", True),
    ("I moved the shelf on 12 May 2026.", False), ("I moved the shelf on 2026-04-19.", False),
])
def test_an_overview_names_no_day_its_notes_do_not_have(text, kept):
    _, out, why = overviews(text, [("I moved the shelf.", "2026-05-19", ""), ("Since the first of March Ada leads us.", "", "")])
    assert (out == text) is kept and (why == {}) is kept and (kept or why == {"unsupported_date": 1})


def test_an_overview_does_not_say_today_since_it_is_read_later():
    today = clock.today()
    word = f"{today.day} {['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][today.month - 1]} {today.year}"
    assert overviews("Today I moved the shelf. It is full since today.", [("I moved the shelf.", today.isoformat(), "")])[1] == f"On {word} I moved the shelf. It is full since {word}."
