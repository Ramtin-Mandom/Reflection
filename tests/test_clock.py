"""The app's own clock and what agents are told about the date. The benchmark once showed answers that followed the day
the test ran instead of the day of the conversation; these cases use other people, days and wordings."""
import json
import re
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path

import pytest

from app import clock, recall, router
from app import remote_request as rr
from app import session_extract as ex
from app.domain import Depth, Feeling, SessionSettings

APP = Path(__file__).resolve().parent.parent / "app"
SETTINGS = SessionSettings(Feeling.READY, Depth.STANDARD, "supportive")


class Alps(tzinfo):
    """Central European time in 2026: summer time from 29 March to 25 October, 01:00 UTC."""
    key = "Europe/Zurich"

    def _summer(self, dt):
        return datetime(2026, 3, 29, 2) <= dt.replace(tzinfo=None) < datetime(2026, 10, 25, 3) and not (
            dt.fold and datetime(2026, 10, 25, 2) <= dt.replace(tzinfo=None))

    def dst(self, dt):
        return timedelta(hours=1 if self._summer(dt) else 0)

    def utcoffset(self, dt):
        return timedelta(hours=1) + self.dst(dt)

    def fromutc(self, dt):
        summer = datetime(2026, 3, 29, 1) <= dt.replace(tzinfo=None) < datetime(2026, 10, 25, 1)
        out = dt + timedelta(hours=2 if summer else 1)
        return out.replace(fold=1) if not summer and datetime(2026, 10, 25, 2) <= out.replace(tzinfo=None) \
            < datetime(2026, 10, 25, 3) else out


def at(text, zone=Alps()):
    fixed = datetime.fromisoformat(text).replace(tzinfo=zone)
    return clock.use(lambda: fixed)


def turn(seq, text, created, role="user"):
    return {"id": f"t{seq}", "seq": seq, "role": role, "text": text, "created_utc": created}


def test_no_module_reads_the_computers_clock_by_itself():
    direct = re.compile(r"\bdate\.today\(|\bdatetime\.(now|utcnow|today)\(|\btime\.localtime\(")
    found = {p.name for p in APP.rglob("*.py") if direct.search(p.read_text(encoding="utf-8"))}
    assert found == {"clock.py"}


def test_the_reference_names_day_time_zone_and_offset():
    with at("2026-07-04T09:05:00"):
        assert clock.reference() == {"current_date": "2026-07-04", "weekday": "Saturday", "current_time": "09:05",
                                     "timezone": "Europe/Zurich", "utc_offset": "+02:00"}
        assert clock.describe(clock.reference()) == "Saturday, 4 Jul 2026, 09:05 (Europe/Zurich, UTC+02:00)"
    assert re.fullmatch(r"[+-]\d\d:\d\d", clock.reference()["utc_offset"])           # the real clock has one too


def test_without_a_known_zone_the_offset_stands_alone(monkeypatch):
    monkeypatch.setattr(clock, "zone_name", lambda: "")
    r = clock.reference(datetime(2026, 1, 2, 8, 0, tzinfo=timezone(timedelta(hours=-3))))
    assert "timezone" not in r and clock.describe(r).endswith("(UTC-03:00)")


@pytest.mark.parametrize("stamp, day, time, offset", [
    ("2026-03-29T00:30:00+00:00", "2026-03-29", "01:30", "+01:00"),         # the last hour before summer time
    ("2026-03-29T01:30:00+00:00", "2026-03-29", "03:30", "+02:00"),         # the hour between two and three never was
    ("2026-10-25T00:30:00+00:00", "2026-10-25", "02:30", "+02:00"),         # the same wall time, twice
    ("2026-10-25T01:30:00+00:00", "2026-10-25", "02:30", "+01:00"),
    ("2026-06-30T22:15:00+00:00", "2026-07-01", "00:15", "+02:00")])        # already the next day here
def test_a_stored_time_keeps_the_offset_of_its_own_moment(stamp, day, time, offset):
    with at("2026-12-01T12:00:00"):
        r = clock.reference(clock.local(stamp))
    assert (r["current_date"], r["current_time"], r["utc_offset"]) == (day, time, offset)


def test_the_main_request_states_the_day_and_only_the_app_can_change_it():
    with at("2026-02-10T21:40:00"):
        req = rr.build(SETTINGS, set(), "T-1", "The dentist is next Tuesday.", [], [], [], now=clock.reference())
    assert "DATE AND TIME (from the app)\nTuesday, 10 Feb 2026, 21:40 (Europe/Zurich, UTC+01:00)" in req.render()
    assert not req.section("now").removable and not req.section("now").editable and req.sources() == {"message"}
    assert "even if you were told another date" in rr.HEADER


def test_earlier_messages_of_another_day_show_their_own_date():
    with at("2026-02-11T00:10:00"):
        history = [turn(1, "I'll call her tomorrow.", "2026-02-10T22:50:00+00:00"), turn(2, "Okay.", "2026-02-10T23:05:00+00:00", "assistant")]
        text = rr.build(SETTINGS, set(), "T-1", "I did it just now.", [], [], history, now=clock.reference()).section("history").text
    assert text == "User [10 Feb 2026, 23:50]: I'll call her tomorrow.\nReflection: Okay."


def test_short_requests_get_the_day_only_when_the_message_needs_one():
    section = [{"id": "c", "name": "Work"}]
    with at("2026-02-10T21:40:00"):
        for ask in (lambda m: recall.tag_request(m, section)[0], lambda m: router.helper_request(m, ["Run"])):
            assert json.loads(ask("Remind me to call the bank tomorrow."))["date"] == "2026-02-10"
            assert "date" not in json.loads(ask("I feel stuck with the report."))


def test_a_yapping_answer_knows_the_day_and_the_reflection_header_never_changes():
    with at("2026-02-10T21:40:00"):
        assert "- Today is Tuesday, 2026-02-10." in rr.header_for("yapping", SETTINGS, clock.reference())
        assert rr.header_for("reflection", SETTINGS, clock.reference()) == rr.HEADER


def frozen(*turns):
    """A chat that is ended on 20 February, long after it was written."""
    f = ex.freeze(list(turns), [{"id": "c-work", "name": "Work"}], [])
    assert f.now["current_date"] == "2026-02-20"
    return f


def test_a_later_end_session_reads_yesterday_from_the_message_not_from_today():
    with at("2026-02-20T10:00:00"):
        f = frozen(turn(1, "Yesterday evening I felt lonely.", "2026-02-10T23:30:00+00:00"),
                   turn(2, "I start the course in March.", "2026-02-11T08:00:00+00:00"))
        sent = json.loads(ex.feelings_request(f))
        report = {"source": "T1", "quote": "Yesterday evening I felt lonely", "feelings": ["lonely"], "about": "me",
                  "time": "past", "date": "2026-02-10", "certain": True}
        found, _ = ex.parse_feelings({"reports": [report]}, f)
        wrong, _ = ex.parse_feelings({"reports": [{**report, "date": "2026-02-19"}]}, f)     # read from the later day
    assert sent["messages"][0] == {"id": "T1", "date": "2026-02-11", "weekday": "Wednesday", "time": "00:30",
                                   "text": "Yesterday evening I felt lonely."}
    assert found[0]["fields"]["day"] == wrong[0]["fields"]["day"] == "2026-02-10"


def test_every_end_session_request_says_what_now_is():
    with at("2026-02-20T10:00:00"):
        f = frozen(turn(1, "I feel fine about work.", "2026-02-20T08:00:00+00:00"))
        new = {"text": "x", "context_ids": ["c-work"], "date": "2026-02-20"}
        asked = [ex.summary_request(f), ex.observe_request(f), ex.feelings_request(f), ex.compare_request([new], [], {})[0],
                 ex.overview_request([])[0]]
    assert [json.loads(a)["now"]["current_date"] for a in asked] == ["2026-02-20"] * 5
    for rules in (ex.SUMMARY_SYSTEM, ex.OBSERVE_SYSTEM, ex.FEELINGS_SYSTEM):
        assert ex.TIME_RULE in rules
