"""The app's only source of the current date, time and time zone, and how they are told to an agent.

Every module asks here instead of `date.today()` or `datetime.now()`, so a test or the benchmark can set one controlled
clock (`use`) that all of them follow. The computer's own clock is never changed.

- `now()` is aware local time. `local(stamp)` turns a stored UTC time into local time with the rules that applied at that
  moment, so a summer message keeps its summer offset.
- `zone_name()` is the IANA name of the zone ("America/Edmonton"), asked from the ICU library that is part of Windows. Where
  it can't be found it is "", and the UTC offset, which is always known, stands alone.
- `reference()` is what a request to an agent states. An agent has no reliable clock of its own, and its client may
  tell it another day than the one the message was written on.
"""
import ctypes
import os
import re
from contextlib import contextmanager
from datetime import datetime, timezone

from app.timefmt import MONTHS, WEEKDAYS

_source = None          # set by `use`: () -> an aware local time


def now():
    return _source() if _source else datetime.now().astimezone()


def today():
    return now().date()


def utc():
    return now().astimezone(timezone.utc)


def local(stamp):
    """The local time of a stored ISO time (or a datetime)."""
    at = datetime.fromisoformat(stamp) if isinstance(stamp, str) else stamp
    return at.astimezone(_source().tzinfo) if _source else at.astimezone()


@contextmanager
def use(source):
    """For tests and the benchmark: `source()` returns the aware local time every module gets while this is open. It
    applies to the whole process, so it is set before any worker starts."""
    global _source
    before, _source = _source, source
    try:
        yield
    finally:
        _source = before


def zone_name():
    if _source:
        return getattr(_source().tzinfo, "key", None) or str(_source().tzinfo or "")
    return _system_zone()


def _system_zone():
    if os.name != "nt":
        path = os.path.realpath("/etc/localtime")
        return path.split("zoneinfo/", 1)[1] if "zoneinfo/" in path else ""
    try:
        ask = ctypes.WinDLL("icu").ucal_getDefaultTimeZone
        ask.argtypes, ask.restype = [ctypes.c_wchar_p, ctypes.c_int32, ctypes.POINTER(ctypes.c_int)], ctypes.c_int32
        name, error = ctypes.create_unicode_buffer(128), ctypes.c_int(0)
        ask(name, 128, ctypes.byref(error))
        return name.value if error.value <= 0 and "/" in name.value else ""
    except (OSError, AttributeError):
        return ""


def offset(at):
    """The UTC offset of an aware time as "-07:00"."""
    text = at.strftime("%z")
    return f"{text[:3]}:{text[3:5]}" if text else ""


def reference(at=None):
    """The moment a request is about, as plain fields: by default now, for a historical message its own local time."""
    at = at or now()
    zone = zone_name()
    return {"current_date": at.date().isoformat(), "weekday": WEEKDAYS[at.weekday()], "current_time": at.strftime("%H:%M"),
            **({"timezone": zone} if zone else {}), "utc_offset": offset(at)}


def describe(r):
    """`reference` in one line: "Tuesday, 15 Dec 2026, 15:00 (America/Edmonton, UTC-07:00)"."""
    y, m, d = r["current_date"].split("-")
    zone = ", ".join(x for x in (r.get("timezone", ""), f"UTC{r['utc_offset']}") if x)
    return f"{r['weekday']}, {int(d)} {MONTHS[int(m) - 1]} {y}, {r['current_time']} ({zone})"


_TIME_WORDS = re.compile(
    r"\b(today|tonight|yesterday|tomorrow|now|ago|since|until|till|by|at \d|soon|later|earlier|lately|recently|"
    r"(last|next|this|past|coming|every) \w+|(mon|tues|wednes|thurs|fri|satur|sun)days?|"
    r"(jan|febr)uary|march|april|may|june|july|august|(sept|nov|dec)ember|october|the \d{1,2}(st|nd|rd|th)|\d{4}|"
    r"mornings?|noon|afternoons?|evenings?|nights?|weeks?|months?|years?|days?|hours?|minutes?|when)\b", re.I)


def mentions_time(text):
    """Whether a message says something that only the current date gives a meaning."""
    return bool(_TIME_WORDS.search(text or ""))


def day_for(text):
    """{"date", "weekday"} for a short request about one message, or {} when its words don't need a day."""
    r = reference()
    return {"date": r["current_date"], "weekday": r["weekday"]} if mentions_time(text) else {}
