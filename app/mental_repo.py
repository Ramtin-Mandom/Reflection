"""The Mental State timeline: what the user reported feeling, when, in their own words.

Each entry stands alone. Two opposite feelings on one day are two entries (or one entry with both); nothing is
averaged, and a day without entries is unknown, not "fine". When something was felt (`day`, `end_day`, `time`) and when
it was recorded (`recorded_utc`) are separate. `time` is only ever a time the user gave; `time_text` keeps their wording
when that isn't exact ("by noon", "this morning"). A feeling can be certain while its day isn't known: then `day` is empty and
the precision "unknown". Such an entry is on no day of the timeline, in no count and in nothing that is shared, until the user
gives it a date. Whether the feeling itself is certain is another matter (`status`). Ratings are optional and stay empty when not given.
There is no risk score. The safety field holds only what the user wrote there, with its time frame and whom it is
about, and it is left out of everything that could be shared (`excerpt`).

The timeline is separate from contexts, ordinary exports, Slack and prompts. Functions commit their own transaction.
"""
import json
from datetime import date, datetime, timedelta

from app import clock, db, stated_time
from app.timefmt import MONTHS, WEEKDAYS

EMOTIONS = ("Calm", "Content", "Hopeful", "Proud", "Grateful", "Loved", "Relieved", "Excited", "Tired", "Numb",
            "Sad", "Lonely", "Anxious", "Overwhelmed", "Angry", "Frustrated", "Ashamed", "Guilty", "Afraid",
            "Hopeless")
RATINGS = ("energy", "hope", "distress")
SCALE = (1, 5)
LINK_KINDS = (("helped", "What helped"), ("trigger", "What seemed to set it off"), ("event", "What happened"),
              ("plan", "Something ahead"), ("follow_up", "How it went later"))
WORDS_CHARS = 2000
UNKNOWN = "unknown"             # as `day`: the user said what they felt, not when. A blank day means today.


class Conflict(Exception):
    pass


def _rating(value, what):
    if value in (None, ""):
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = 0
    if not SCALE[0] <= n <= SCALE[1]:
        raise ValueError(f"{what} goes from {SCALE[0]} to {SCALE[1]}, or stays empty")
    return n


def _day(value, what="The date"):
    try:
        return date.fromisoformat((value or "").strip()).isoformat()
    except ValueError:
        raise ValueError(f"{what} must look like 2026-05-31") from None


def _fields(day=None, time=None, end_day=None, emotions=(), words="", energy=None, hope=None, distress=None,
            support="", links=(), safety_text="", safety_when="", safety_about="", time_text="", now=None):
    now = now or clock.now()
    undated = day == UNKNOWN
    day = None if undated else _day(day) if day else now.date().isoformat()
    end_day = _day(end_day, "The end date") if end_day else None
    if undated and end_day:
        raise ValueError("Write the start date too")
    if end_day and end_day < day:
        raise ValueError("The end date is before the start date")
    if day and max(day, end_day or day) > now.date().isoformat():
        raise ValueError("This date is in the future")
    time = (time or "").strip() or None
    if time:
        try:
            time = datetime.strptime(time, "%H:%M").strftime("%H:%M")
        except ValueError:
            raise ValueError("The time must look like 21:30") from None
    if end_day == day:
        end_day = None
    felt = {}
    for e in emotions or ():
        name, intensity = e if isinstance(e, (tuple, list)) else (e, None)
        name = str(name).strip()[:40]
        if name and name.lower() not in {k.lower() for k in felt}:
            felt[name] = _rating(intensity, "Intensity")
    links = [(k, str(t).strip()[:300]) for k, t in links or () if str(t).strip()]
    if any(k not in dict(LINK_KINDS) for k, _ in links):
        raise ValueError("unknown kind of note")
    if safety_when not in ("", "now", "past", "unclear") or safety_about not in ("", "me", "someone_else"):
        raise ValueError("unknown safety choice")
    row = {"day": day, "end_day": end_day, "time": None if end_day else time,
           "time_text": " ".join((time_text or "").split())[:stated_time.WORDS_CHARS],
           "precision": "unknown" if undated else "range" if end_day else "time" if time else "day", "zone": now.strftime("%z"),
           "words": (words or "").strip()[:WORDS_CHARS], "energy": _rating(energy, "Energy"),
           "hope": _rating(hope, "Hope"), "distress": _rating(distress, "Distress"),
           "support": (support or "").strip()[:300], "safety_text": (safety_text or "").strip()[:500],
           "safety_when": safety_when if safety_text.strip() else "",
           "safety_about": safety_about if safety_text.strip() else ""}
    if not (felt or links or row["words"] or row["support"] or row["safety_text"]
            or any(row[r] is not None for r in RATINGS)):
        raise ValueError("Choose a feeling or write something first")
    return row, felt, links


def _write_parts(conn, entry_id, felt, links):
    conn.execute("DELETE FROM mental_emotions WHERE entry_id = ?", (entry_id,))
    conn.execute("DELETE FROM mental_links WHERE entry_id = ?", (entry_id,))
    conn.executemany("INSERT INTO mental_emotions(entry_id, emotion, intensity) VALUES(?,?,?)",
                     [(entry_id, e, i) for e, i in felt.items()])
    conn.executemany("INSERT INTO mental_links(id, entry_id, kind, text) VALUES(?,?,?,?)",
                     [(db.new_id(), entry_id, k, t) for k, t in links])


def add(conn, source="check_in", status="confirmed", session_id=None, commit_id=None, **fields):
    with conn:
        return insert(conn, source, status, session_id, commit_id, **fields)


def insert(conn, source="check_in", status="confirmed", session_id=None, commit_id=None, **fields):
    """Like `add`, inside the caller's transaction (End session, app/session_commit.py)."""
    row, felt, links = _fields(**fields)
    eid, now = db.new_id(), db.utc_now()
    row.update(id=eid, recorded_utc=now, updated_utc=now, source=source, status=status, session_id=session_id,
               commit_id=commit_id)
    conn.execute(f"INSERT INTO mental_entries({', '.join(row)}) VALUES({', '.join('?' * len(row))})",
                 tuple(row.values()))
    _write_parts(conn, eid, felt, links)
    return eid


def confirm(conn, entry_id):
    """The user says a report found in a conversation is right."""
    with conn:
        conn.execute("UPDATE mental_entries SET status = 'confirmed', version = version + 1, updated_utc = ? "
                     "WHERE id = ? AND status != 'confirmed'", (db.utc_now(), entry_id))


def exists_like(conn, day, words, emotions, time=None):
    """True when the same report is already on that day, for example written as a check-in. The same words found in a
    conversation for another stated time of that day are another report. `day` UNKNOWN looks among those without a date."""
    return any(e["words"].strip() == words.strip() and {n.lower() for n, _ in e["emotions"]} == {n.lower() for n in emotions}
               and not (time and e["time"] and time != e["time"] and e["source"] == "conversation")
               for e in (undated(conn) if day == UNKNOWN else entries(conn, day, day))) if words.strip() else False


def remove_unchanged(conn, entry_id):
    """For Undo, inside its transaction. True: removed, False: kept because the user changed it, None: gone."""
    row = conn.execute("SELECT version FROM mental_entries WHERE id = ?", (entry_id,)).fetchone()
    if row is None or row["version"] != 1:
        return None if row is None else False
    conn.execute("DELETE FROM mental_entries WHERE id = ?", (entry_id,))
    return True


def update(conn, entry_id, expected_version=None, **fields):
    """Replaces what an entry says. When it was recorded and where it came from stay as they were. The wording of its
    time stays as long as the date and the time do; a corrected time replaces it, and a date that was missing doesn't."""
    row, felt, links = _fields(**fields)
    old = conn.execute("SELECT version, day, end_day, time, time_text FROM mental_entries WHERE id = ?", (entry_id,)).fetchone()
    if old is None or (expected_version is not None and old["version"] != expected_version):
        raise Conflict("This entry changed or was deleted since you opened it")
    row.pop("zone")
    if "time_text" not in fields and (
            old["day"] is None and row["time"] == old["time"] or all(row[k] == old[k] for k in ("day", "end_day", "time"))):
        row["time_text"] = old["time_text"]
    with conn:
        conn.execute(f"UPDATE mental_entries SET {', '.join(f'{k} = ?' for k in row)}, version = version + 1, "
                     "status = 'confirmed', updated_utc = ? WHERE id = ?", (*row.values(), db.utc_now(), entry_id))
        _write_parts(conn, entry_id, felt, links)


def delete(conn, entry_id):
    with conn:
        conn.execute("DELETE FROM mental_entries WHERE id = ?", (entry_id,))


def _full(conn, row):
    e = dict(row)
    e["emotions"] = [(r["emotion"], r["intensity"]) for r in conn.execute(
        "SELECT emotion, intensity FROM mental_emotions WHERE entry_id = ? ORDER BY rowid", (row["id"],))]
    e["links"] = [(r["kind"], r["text"]) for r in conn.execute(
        "SELECT kind, text FROM mental_links WHERE entry_id = ? ORDER BY rowid", (row["id"],))]
    return e


def get(conn, entry_id):
    row = conn.execute("SELECT * FROM mental_entries WHERE id = ?", (entry_id,)).fetchone()
    return _full(conn, row) if row else None


def _in_order(rows):
    """By day, then by time. An entry that names a part of the day stands where that part begins; one that says nothing
    comes first in its day. Without a day: after all others."""
    return sorted(rows, key=lambda r: (r["day"] or "9999", stated_time.sort_time(r["time"], r["time_text"])))


def entries(conn, start, end):
    """Entries that touch the days from `start` to `end` (ISO dates, both included), in time order."""
    return [_full(conn, r) for r in _in_order(conn.execute(
        "SELECT * FROM mental_entries WHERE day <= ? AND COALESCE(end_day, day) >= ? ORDER BY recorded_utc, rowid",
        (end, start)))]


def undated(conn):
    """The entries whose day isn't known, the newest report first. They belong to no period."""
    return [_full(conn, r) for r in conn.execute("SELECT * FROM mental_entries WHERE day IS NULL ORDER BY recorded_utc DESC, rowid DESC")]


def window(kind, anchor):
    """(first day, last day) of the day, week (from Monday) or month around `anchor`."""
    d = date.fromisoformat(anchor)
    if kind == "day":
        return anchor, anchor
    if kind == "week":
        first = d - timedelta(days=d.weekday())
        return first.isoformat(), (first + timedelta(days=6)).isoformat()
    if kind == "month":
        after = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
        return d.replace(day=1).isoformat(), (after - timedelta(days=1)).isoformat()
    raise ValueError(f"unknown range {kind!r}")


def timeline(conn, start, end):
    """[(day, entries)] for every day of the range. A day with no entries has an empty list: it is unknown."""
    first, last = date.fromisoformat(_day(start)), date.fromisoformat(_day(end))
    if last < first:
        raise ValueError("The end date is before the start date")
    if (last - first).days > 366:
        raise ValueError("Choose a range of up to one year")
    found = entries(conn, first.isoformat(), last.isoformat())
    out = []
    for n in range((last - first).days + 1):
        day = (first + timedelta(days=n)).isoformat()
        out.append((day, [e for e in found if max(e["day"], first.isoformat()) == day]))
    return out


def counts(days):
    """What a range is based on: {"entries", "days", "of"} (days with an entry, out of all days)."""
    return {"entries": sum(len(e) for _, e in days), "days": sum(1 for _, e in days if e), "of": len(days)}


def day_text(iso):
    d = date.fromisoformat(iso)
    return f"{WEEKDAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1]} {d.year}"


def time_text(entry):
    """The time of day with the user's wording where it isn't exact: "12:00 (“by noon”)", "“this morning”" or ""."""
    said = f"“{entry['time_text'].lower()}”" if entry.get("time_text") else ""
    return f"{entry['time']} ({said})" if entry.get("time") and said else entry.get("time") or said


def when_text(entry):
    if entry["day"] in (None, UNKNOWN):
        return ", ".join(x for x in ("Date unknown", time_text(entry)) if x)
    day = f"{day_text(entry['day'])}{' to ' + day_text(entry['end_day']) if entry.get('end_day') else ''}"
    return ", ".join(x for x in (day, time_text(entry)) if x)


def feelings_text(entry):
    return ", ".join(f"{name} ({i} of {SCALE[1]})" if i else name for name, i in entry["emotions"])


def describe(entry):
    """The entry as readable lines, without its date and without the safety note."""
    lines = [x for x in (feelings_text(entry), entry["words"]) if x]
    rated = ", ".join(f"{r} {entry[r]} of {SCALE[1]}" for r in RATINGS if entry[r] is not None)
    if rated:
        lines.append(rated[0].upper() + rated[1:])
    if entry["support"]:
        lines.append(f"Support wanted: {entry['support']}")
    names = dict(LINK_KINDS)
    return lines + [f"{names.get(k, k)}: {t}" for k, t in entry["links"]]


def excerpt(entry):
    """One entry as it may be shared after review. The safety note is never in it."""
    return f"[{when_text(entry)}] " + "; ".join(describe(entry))


def recent_for_sharing(conn, today, limit=3, days=7):
    """The newest few confirmed entries of the last week, oldest first. Entries that hold only a safety note
    have nothing to share."""
    start = (date.fromisoformat(today) - timedelta(days=days - 1)).isoformat()
    found = [e for e in entries(conn, start, today) if e["status"] == "confirmed" and describe(e)]
    return found[-limit:]


def forget_session(conn, session_id, keep_derived):
    """Runs inside the deletion's transaction. Check-ins the user made themself always survive."""
    if not keep_derived:
        conn.execute("DELETE FROM mental_entries WHERE session_id = ? AND source != 'check_in'", (session_id,))


def count_from_session(conn, session_id):
    return conn.execute("SELECT COUNT(*) FROM mental_entries WHERE session_id = ? AND source != 'check_in'",
                        (session_id,)).fetchone()[0]


def export_json(conn, exported_utc):
    """The separate, explicit export of the whole timeline, safety notes included."""
    rows = [_full(conn, r) for r in _in_order(conn.execute("SELECT * FROM mental_entries ORDER BY recorded_utc, rowid"))]
    for e in rows:
        e["emotions"] = [{"emotion": n, "intensity": i} for n, i in e["emotions"]]
        e["links"] = [{"kind": k, "text": t} for k, t in e["links"]]
    return json.dumps({"format": "reflection-mental-state", "schema_version": 1, "exported_utc": exported_utc,
                       "entries": rows}, indent=2, ensure_ascii=False) + "\n"
