"""What a stored date has to say, may say and must not say. Used by the answer keys from version 2.2 of the benchmark on.

`day_offset` ("the day of the chat plus n") can only ask for one exact day. Three different times belong to a statement: when it
happened, when the user said or corrected it, and when the app wrote it down. An answer key describes them with `when`:

    {"day": "2026-12-14"} or {"day_offset": -1}   exactly this day
    {"month": "2026-08"}, {"year": "2026"}        this month or year; a day would be made up
    {"period": ["2026-06", "2026-09"]}            anywhere in it, no finer than `precision` allows
    {"before": "2026-09"}, {"after": "2026-05"}   an order, alone or with one of the others
    {"unknown": true}                             the user didn't say: no date at all
    "precision": ["month", "unknown"]             the precisions that are allowed, instead of the usual one
    "never": ["day"]                              precisions that would claim more than was said
    "words": "August"                             an entry without a date is fine too when its own words say this
    "recorded_offset": 0                          the day the app wrote it down, counted from the chat

A correction is described at the statement that makes it: "corrects": {"note": "t8", "wrong": "2026-09", "wrong_words": "September"}.
Which of two statements holds now is a question about the record (`current`), not about a date.
"""
import re
from datetime import date, datetime, timedelta

PRECISIONS = {0: "unknown", 4: "year", 7: "month", 10: "day"}
KEYS = {"day", "day_offset", "month", "year", "period", "before", "after", "unknown", "precision", "never", "words", "recorded_offset"}
KINDS = ("day", "day_offset", "month", "year", "period", "unknown")
USUAL = {"day": ("day",), "day_offset": ("day",), "month": ("month",), "year": ("year",), "period": ("year", "month"), "unknown": ("unknown",)}
_DENIED = r"(?:\bnot|n't|\bnever|\binstead of|\brather than|\bno longer|\bwrongly|\bmistakenly|\bpreviously|\bused to say)\b[^.;,]{0,24}$"


def invalid(spec):
    """What is wrong with a `when` of an answer key, or ""."""
    if not isinstance(spec, dict) or set(spec) - KEYS:
        return "it has an unknown field"
    kinds = [k for k in KINDS if k in spec]
    if len(kinds) > 1 or not kinds and not {"before", "after"} & set(spec):
        return "it needs one kind of date, or an order"
    if any(p not in PRECISIONS.values() for k in ("precision", "never") for p in spec.get(k, ())):
        return "it names an unknown precision"
    for k, size in (("day", 10), ("month", 7), ("year", 4)):
        if k in spec and (len(spec[k]) != size or not _real(spec[k])):
            return f"its {k} is no {k}"
    if "period" in spec and not (len(spec["period"]) == 2 and all(map(_real, spec["period"])) and spec["period"][0] <= spec["period"][1]):
        return "its period is none"
    return ""


def _real(value):
    try:
        date.fromisoformat((value + "-01-01")[:10] if len(value) == 4 else f"{value}-01" if len(value) == 7 else value)
    except ValueError:
        return False
    return len(value) in PRECISIONS


def problems(spec, stored, today, text="", recorded=None, zone=None):
    """Why a stored date doesn't fit: [] or some of "value", "precision", "order" and "recorded", each with what was found."""
    out, stored = [], stored or ""
    have = PRECISIONS.get(len(stored), "day")
    kind = next((k for k in KINDS if k in spec), None)
    if not stored and spec.get("words") and asserts(text, spec["words"]):
        kind = None                                                    # its own words date it
    elif not stored and "unknown" in spec.get("precision", ()):
        kind = None                                                    # no date is as good as the right one
    elif kind == "unknown":
        if stored:
            out.append(("value", f"{stored}, which nobody said"))
    elif kind == "period":
        first, last = spec["period"]
        if not stored or stored[:len(first)] < first[:len(stored)] or stored[:len(last)] > last[:len(stored)]:
            out.append(("value", stored or "no date"))
    elif kind:
        want = (today + timedelta(days=spec[kind])).isoformat() if kind == "day_offset" else spec[kind]
        n = min(len(want), len(stored))
        if not stored or stored[:n] != want[:n]:
            out.append(("value", stored or "no date"))
    if kind:
        allowed = [p for p in spec.get("precision", USUAL[kind]) if p not in spec.get("never", ())]
        if not out and have not in allowed:
            out.append(("precision", f"{stored or 'no date'}: {have}, allowed {' or '.join(allowed)}"))
    elif stored and have in spec.get("never", ()):
        out.append(("precision", f"{stored}: {have}"))
    for k in ("before", "after"):
        if k in spec:
            n = min(len(spec[k]), len(stored))
            if not n or (stored[:n] >= spec[k][:n] if k == "before" else stored[:n] <= spec[k][:n]):
                out.append(("order", f"{stored or 'no date'} is not {k} {spec[k]}"))
    if "recorded_offset" in spec and recorded is not None:
        out += [("recorded", x)] if (x := misrecorded(spec, recorded, today, zone)) else []
    return out


def misrecorded(spec, recorded, today, zone=None):
    """The day an entry says it was written down, when that isn't the expected one, or ""."""
    try:
        day = datetime.fromisoformat(recorded).astimezone(zone).date()
    except (TypeError, ValueError):
        return "no time of recording"
    want = today + timedelta(days=spec.get("recorded_offset", 0))
    return "" if day == want else f"recorded on {day}, expected {want}"


def asserts(text, value):
    """Does the text say this, or only mention it to deny it? "August, not September" says August and doesn't say September."""
    return any(not re.search(_DENIED, text[:m.start()], re.I) for m in re.finditer(rf"\b{re.escape(value)}\b", text, re.I))


def current(entry):
    """Does an entry of the record still count as how things are? A corrected note does, with its new text; one that was withdrawn,
    disputed or followed by another one doesn't."""
    return entry["status"] in ("confirmed", "tentative") and not entry.get("superseded_by")
