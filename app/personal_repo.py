"""The personal record: dated observations and longer-lived items, linked to sections.

A section is an existing context, and its stable ID is its tag. A section's history merges two sources:

- the paragraphs already in the context's text (dated ones start with "5 Dec 2026: ", as End session writes them;
  anything else is legacy background whose date is unknown and stays unknown), read as they are and never copied;
- observations, each stored once and linked to one or more sections.

A correction (it was recorded wrongly) and a change over time (it was true and has changed) are different: the
first replaces the text and keeps the old one as a revision, the second adds a new dated observation, and the old one
says which note took its place (`superseded_by`). What the user takes back becomes "disputed": kept, never used.
Functions here commit their own transaction, except the `insert_*` and `remove_*` ones, which run inside the End
session commit (app/session_commit.py). Nothing calls a model.
"""
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date

from app import clock, db, ledger
from app.timefmt import MONTHS

CATEGORIES = (("fact", "Fact about me"), ("value", "Value"), ("belief", "Belief"), ("strength", "Strength"),
              ("difficulty", "Recurring difficulty"), ("trigger", "Trigger I reported"),
              ("relationship", "Relationship"), ("strategy", "Strategy and how it went"),
              ("need", "Need or preference"), ("aspiration", "Aspiration"), ("life_event", "Life event"),
              ("question", "Open question"))
STATUSES = ("tentative", "confirmed", "disputed", "archived")
ORIGINS = ("user_entry", "user_statement", "model_inference")
TEXT_CHARS = 1200
OVERVIEW_BYTES = 600            # 200 tokens by the estimate in app/recall.py
CHUNK_BYTES = 390               # one legacy excerpt: small enough for the "recent changes" budget with its label

_STAMP = re.compile(r"^(\d{1,2}) ([A-Z][a-z]{2}) (\d{4}): ")


class Conflict(Exception):
    """The record changed since it was shown."""


@dataclass(frozen=True)
class Entry:
    """One line of a section's history. `source`: "observation" (editable here) or "context" (a paragraph of the
    context's own text, edited there)."""
    id: str
    version: int
    text: str
    date: str = ""              # YYYY, YYYY-MM or YYYY-MM-DD; "" when unknown
    status: str = "confirmed"
    stance: str = "support"
    origin: str = "user_entry"
    source: str = "observation"
    session_id: str | None = None
    event: str = ""             # the happening it belongs to with other notes (`app/events.py`)
    updated: bool = False       # a later note of the same theme says how it is now
    recorded: str = ""          # the day it was written down
    again: str = ""             # the last day the user said the same, when that was later
    theme: str = ""             # the theme it belongs to, and what kind of theme that is ("strategy", "difficulty")
    kind: str = ""
    over: str = ""              # it was true and has changed since: the date of the note that took its place ...
    successor: str = ""         # ... and that note's ID
    corrected: int = 0          # the version in which it was last corrected
    told: str = ""              # the day of the conversation it comes from, for one an End session wrote
    over_told: bool = False     # nobody said since when it is over: `over` is the day the user told it

    @property
    def order(self):
        """Its place among the others: its date, or for one without a date the day the user told it. Only for sorting and for
        "recent"; it is never shown or sent as the date of what happened."""
        return self.date or self.told

    @property
    def ref(self):
        return f"entry:{self.id}@{self.version}"


def clean_date(value):
    """(date, precision) for YYYY, YYYY-MM or YYYY-MM-DD; blank means unknown. Anything else is refused."""
    value = (value or "").strip()
    if not value:
        return None, "unknown"
    m = re.fullmatch(r"(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?", value)
    try:
        date(int(m[1]), int(m[2] or 1), int(m[3] or 1))
    except (TypeError, ValueError):
        raise ValueError("Write the date as 2026, 2026-05 or 2026-05-31, or leave it empty") from None
    return value, "day" if m[3] else "month" if m[2] else "year"


def date_label(value):
    if not value:
        return "date unknown"
    parts = value.split("-")
    if len(parts) == 1:
        return parts[0]
    month = MONTHS[int(parts[1]) - 1]
    return f"{month} {parts[0]}" if len(parts) == 2 else f"{int(parts[2])} {month} {parts[0]}"


def _clean(text, what="The entry"):
    text = (text or "").strip()
    if not text:
        raise ValueError(f"{what} needs some text")
    if len(text) > TEXT_CHARS:
        raise ValueError(f"{what} can have at most {TEXT_CHARS} characters")
    return text


def _check(value, allowed, what):
    if value not in allowed:
        raise ValueError(f"unknown {what}: {value!r}")
    return value


# ---------------------------------------------------------------- shared record keeping

_TABLES = {"item": "personal_items", "observation": "personal_observations"}


def _row(conn, record_type, record_id, expected_version=None):
    row = conn.execute(f"SELECT * FROM {_TABLES[record_type]} WHERE id = ?", (record_id,)).fetchone()
    if row is None:
        raise Conflict("This entry no longer exists")
    if expected_version is not None and row["version"] != expected_version:
        raise Conflict("This entry changed since you opened it")
    return dict(row)


def _change(conn, record_type, record_id, changes, reason, expected_version=None, commit_id=None):
    """Writes the changed columns, raises the version and keeps the earlier values as a revision."""
    old = _row(conn, record_type, record_id, expected_version)
    changes = {k: v for k, v in changes.items() if old[k] != v}
    if not changes:
        return old["version"]
    version, now = old["version"] + 1, db.utc_now()
    sets = ", ".join(f"{k} = ?" for k in changes)
    conn.execute(f"UPDATE {_TABLES[record_type]} SET {sets}, version = ?, updated_utc = ? WHERE id = ?",
                 (*changes.values(), version, now, record_id))
    conn.execute("INSERT INTO personal_revisions(id, record_type, record_id, version, old_json, new_json, reason, "
                 "commit_id, created_utc) VALUES(?,?,?,?,?,?,?,?,?)",
                 (db.new_id(), record_type, record_id, version, json.dumps({k: old[k] for k in changes}),
                  json.dumps(changes), reason, commit_id, now))
    if record_type == "observation":
        only_status = changes.keys() == {"status"}         # the same words and day: what rests on them only asks whether they still count
        ledger.source_changed(conn, record_id, commit_id, old["version"] if only_status else None)
    return version


def revisions(conn, record_id):
    """Earlier values, oldest first."""
    return [{**dict(r), "old": json.loads(r["old_json"]), "new": json.loads(r["new_json"])} for r in conn.execute(
        "SELECT * FROM personal_revisions WHERE record_id = ? ORDER BY version", (record_id,))]


def _erase(conn, record_type, record_id):
    """Removes a record with everything that repeats its content: revisions and evidence notes."""
    if record_type == "observation":
        ledger.source_gone(conn, record_id)
    conn.execute("DELETE FROM personal_revisions WHERE record_id = ?", (record_id,))
    conn.execute("DELETE FROM personal_evidence WHERE record_id = ?", (record_id,))
    conn.execute(f"DELETE FROM {_TABLES[record_type]} WHERE id = ?", (record_id,))
    # A generated overview that used this record would still repeat it. The section falls back to its dated notes.
    conn.execute("DELETE FROM section_views WHERE origin != 'user_entry' AND instr(sources_json, ?) > 0", (record_id,))


def _mark_stale(conn, context_ids):
    conn.executemany("UPDATE section_views SET stale = 1 WHERE context_id = ?", [(c,) for c in context_ids])


def _link(conn, table, column, record_id, context_ids):
    ids = list(dict.fromkeys(context_ids or []))
    if not ids:
        raise ValueError("Choose at least one section")
    conn.execute(f"DELETE FROM {table} WHERE {column} = ?", (record_id,))
    conn.executemany(f"INSERT INTO {table}({column}, context_id) VALUES(?, ?)", [(record_id, c) for c in ids])
    _mark_stale(conn, ids)


def add_evidence(conn, record_type, record_id, session_id=None, turn_id=None, start=None, end=None, note=""):
    eid = db.new_id()
    conn.execute("INSERT INTO personal_evidence(id, record_type, record_id, session_id, turn_id, start_pos, end_pos, "
                 "note) VALUES(?,?,?,?,?,?,?,?)", (eid, record_type, record_id, session_id, turn_id, start, end, note))
    return eid


def has_evidence(conn, observation_id, turn_id, start, end):
    """Is this very passage already a source of the observation?"""
    return conn.execute("SELECT 1 FROM personal_evidence WHERE record_type = 'observation' AND record_id = ? AND turn_id = ? "
                        "AND start_pos IS ? AND end_pos IS ?", (observation_id, turn_id, start, end)).fetchone() is not None


# ---------------------------------------------------------------- observations

def add_observation(conn, context_ids, text, event_date="", origin="user_entry", status="confirmed",
                    stance="support", item_id=None, commit_id=None, source_key=None, session_id=None, turn_id=None,
                    evidence_note=""):
    """Stores one dated event or statement, linked to every section it belongs to."""
    if not context_ids:
        raise ValueError("Choose at least one section")
    with conn:
        return insert_observation(conn, context_ids, text, event_date, origin, status, stance, item_id, commit_id,
                                  source_key, session_id, turn_id, note=evidence_note)


def insert_observation(conn, context_ids, text, event_date="", origin="user_entry", status="confirmed",
                       stance="support", item_id=None, commit_id=None, source_key=None, session_id=None, turn_id=None,
                       start=None, end=None, note="", topic=""):
    """Inside the caller's transaction. With a `commit_id`, the same `source_key` is stored once: a repeated call
    returns the existing ID. Without any context the note is "unfiled": kept, shown for filing, and used nowhere."""
    text = _clean(text)
    when, precision = clean_date(event_date)
    _check(origin, ORIGINS, "origin")
    _check(status, STATUSES, "status")
    _check(stance, ("support", "contradict", "clarify"), "stance")
    if commit_id:
        found = conn.execute("SELECT id FROM personal_observations WHERE commit_id = ? AND source_key = ?",
                             (commit_id, source_key or "")).fetchone()
        if found:
            return found["id"]
    oid, now = db.new_id(), db.utc_now()
    conn.execute("INSERT INTO personal_observations(id, item_id, commit_id, source_key, text, event_date, "
                 "precision, stance, origin, status, recorded_utc, updated_utc, unfiled, topic) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (oid, item_id, commit_id, source_key or "", text, when, precision, stance, origin, status, now, now,
                  int(not context_ids), topic))
    if context_ids:
        _link(conn, "observation_contexts", "observation_id", oid, context_ids)
    if session_id or turn_id or note:
        add_evidence(conn, "observation", oid, session_id, turn_id, start, end, note)
    if item_id:
        _touch_item(conn, item_id)
    return oid


def observation(conn, observation_id):
    row = conn.execute("SELECT * FROM personal_observations WHERE id = ?", (observation_id,)).fetchone()
    if row is None:
        return None
    return {**dict(row), "context_ids": _contexts_of(conn, "observation_contexts", "observation_id", observation_id)}


def unfiled(conn):
    """Notes that belong to no section yet, oldest first."""
    return [dict(r) for r in conn.execute("SELECT * FROM personal_observations WHERE unfiled = 1 AND status IN ('confirmed', 'tentative') "
                                          "ORDER BY recorded_utc, rowid")]


def _contexts_of(conn, table, column, record_id):
    return [r[0] for r in conn.execute(f"SELECT context_id FROM {table} WHERE {column} = ? ORDER BY context_id",
                                       (record_id,))]


def correct_observation(conn, observation_id, text=None, event_date=None, context_ids=None, expected_version=None):
    """The entry was recorded wrongly: replaces it, keeping the earlier wording as a revision."""
    changes = {}
    if text is not None:
        changes["text"] = _clean(text)
    if event_date is not None:
        changes["event_date"], changes["precision"] = clean_date(event_date)
    with conn:
        version = _change(conn, "observation", observation_id, changes, "correction", expected_version)
        _mark_stale(conn, _contexts_of(conn, "observation_contexts", "observation_id", observation_id))
        if context_ids is not None:
            _link(conn, "observation_contexts", "observation_id", observation_id, context_ids)
            conn.execute("UPDATE personal_observations SET unfiled = 0 WHERE id = ?", (observation_id,))
            ledger.source_changed(conn, observation_id)
    return version


def add_change(conn, observation_id, text, event_date=""):
    """The entry was true and has changed since: the old one stays, a new dated one follows it."""
    old = observation(conn, observation_id)
    if old is None:
        raise Conflict("This entry no longer exists")
    with conn:
        oid = insert_observation(conn, old["context_ids"], text, event_date, stance="clarify", item_id=old["item_id"])
        supersede(conn, observation_id, oid)
    return oid


def supersede(conn, observation_id, successor_id):
    """Inside the caller's transaction: `successor_id` tells how it is now. The old note stays true for its time, and its text and
    version stay. When the successor is deleted (Undo does that too), the old one simply holds again."""
    conn.execute("UPDATE personal_observations SET superseded_by = ? WHERE id = ? AND id != ?",
                 (successor_id, observation_id, successor_id))
    ledger.source_changed(conn, observation_id)
    _mark_stale(conn, _contexts_of(conn, "observation_contexts", "observation_id", observation_id))


def amend(conn, record_type, record_id, changes, reason, expected_version, commit_id):
    """Inside the End session commit: what the user corrected or took back in the conversation. The earlier values stay as a
    revision with the commit's ID. Returns the version."""
    version = _change(conn, record_type, record_id, changes, reason, expected_version, commit_id)
    table, column = ("observation_contexts", "observation_id") if record_type == "observation" else ("personal_contexts", "item_id")
    _mark_stale(conn, _contexts_of(conn, table, column, record_id))
    if record_type == "observation" and (item := _row(conn, record_type, record_id)["item_id"]):
        _touch_item(conn, item)
    return version


def undo_amend(conn, record_type, record_id, version, commit_id):
    """For Undo, inside its transaction: puts back what `amend` changed. True: done, False: kept because the record changed
    again since or its earlier wording was deleted, None: the record is gone. The version still goes up, so a conversation that
    has the withdrawn wording gets the restored one."""
    row = conn.execute(f"SELECT version FROM {_TABLES[record_type]} WHERE id = ?", (record_id,)).fetchone()
    if row is None:
        return None
    done = conn.execute("SELECT id, old_json FROM personal_revisions WHERE record_id = ? AND version = ? AND commit_id = ?",
                        (record_id, version, commit_id)).fetchone()
    if row["version"] != version or done is None:
        return False
    old = json.loads(done["old_json"])
    conn.execute(f"UPDATE {_TABLES[record_type]} SET {', '.join(f'{k} = ?' for k in old)}, version = version + 1, updated_utc = ? "
                 "WHERE id = ?", (*old.values(), db.utc_now(), record_id))
    conn.execute("DELETE FROM personal_revisions WHERE id = ?", (done["id"],))
    if record_type == "observation":
        ledger.source_changed(conn, record_id, same_as=version if old.keys() == {"status"} else version - 1)
        _mark_stale(conn, _contexts_of(conn, "observation_contexts", "observation_id", record_id))
        if item := _row(conn, record_type, record_id)["item_id"]:
            _touch_item(conn, item)
    return True


def set_observation_status(conn, observation_id, status):
    _check(status, STATUSES, "status")
    with conn:
        version = _change(conn, "observation", observation_id, {"status": status}, "status")
        _mark_stale(conn, _contexts_of(conn, "observation_contexts", "observation_id", observation_id))
    return version


def _delete_observation(conn, observation_id):
    _mark_stale(conn, _contexts_of(conn, "observation_contexts", "observation_id", observation_id))
    replaced = [r[0] for r in conn.execute("SELECT id FROM personal_observations WHERE superseded_by = ?", (observation_id,))]
    _erase(conn, "observation", observation_id)
    for i in replaced:                                  # they hold again
        ledger.source_changed(conn, i)


def delete_observation(conn, observation_id):
    with conn:
        _delete_observation(conn, observation_id)


# ---------------------------------------------------------------- items and relations

def add_item(conn, category, title, context_ids, text="", origin="user_entry", status=None):
    with conn:
        return insert_item(conn, category, title, context_ids, text, origin, status)


def insert_item(conn, category, title, context_ids, text="", origin="user_entry", status=None):
    _check(category, [c for c, _ in CATEGORIES], "category")
    _check(origin, ORIGINS, "origin")
    status = _check(status or ("tentative" if origin == "model_inference" else "confirmed"), STATUSES, "status")
    title = _clean(title, "The title")[:200]
    iid, now = db.new_id(), db.utc_now()
    conn.execute("INSERT INTO personal_items(id, category, title, text, origin, status, created_utc, updated_utc) "
                 "VALUES(?,?,?,?,?,?,?,?)", (iid, category, title, (text or "").strip()[:TEXT_CHARS], origin,
                                             status, now, now))
    _link(conn, "personal_contexts", "item_id", iid, context_ids)
    return iid


def assign_item(conn, observation_id, item_id):
    """Groups an observation under an item, inside the caller's transaction. Its own text and version stay."""
    conn.execute("UPDATE personal_observations SET item_id = ? WHERE id = ?", (item_id, observation_id))
    _touch_item(conn, item_id)


def _touch_item(conn, item_id):
    row = conn.execute("SELECT MIN(event_date), MAX(event_date) FROM personal_observations WHERE item_id = ?",
                       (item_id,)).fetchone()
    conn.execute("UPDATE personal_items SET first_observed = ?, last_observed = ? WHERE id = ?",
                 (row[0], row[1], item_id))


def list_items(conn, context_id=None, include_archived=False):
    where, params = ["1 = 1"], []
    if context_id:
        where.append("id IN (SELECT item_id FROM personal_contexts WHERE context_id = ?)")
        params.append(context_id)
    if not include_archived:
        where.append("status != 'archived'")
    return [{**dict(r), "context_ids": _contexts_of(conn, "personal_contexts", "item_id", r["id"])}
            for r in conn.execute(f"SELECT * FROM personal_items WHERE {' AND '.join(where)} "
                                  "ORDER BY category, title COLLATE NOCASE", params)]


def item(conn, item_id):
    row = conn.execute("SELECT * FROM personal_items WHERE id = ?", (item_id,)).fetchone()
    return dict(row) if row else None


def update_item(conn, item_id, reason="correction", expected_version=None, **changes):
    """Changes title, text, category or status. `reason`: "correction" or "change" (over time)."""
    _check(reason, ("correction", "change", "status"), "reason")
    if set(changes) - {"title", "text", "category", "status"}:
        raise ValueError("unknown field")
    if "title" in changes:
        changes["title"] = _clean(changes["title"], "The title")[:200]
    if "status" in changes:
        _check(changes["status"], STATUSES, "status")
    if "category" in changes:
        _check(changes["category"], [c for c, _ in CATEGORIES], "category")
    with conn:
        version = _change(conn, "item", item_id, changes, reason, expected_version)
        _mark_stale(conn, _contexts_of(conn, "personal_contexts", "item_id", item_id))
    return version


def delete_item(conn, item_id):
    """Deletes the item, its revisions and relations. Observations it was built on stay in the history."""
    with conn:
        _mark_stale(conn, _contexts_of(conn, "personal_contexts", "item_id", item_id))
        _erase(conn, "item", item_id)


def relate(conn, from_item, to_item, kind, status="tentative"):
    with conn:
        return insert_relation(conn, from_item, to_item, kind, status)


def insert_relation(conn, from_item, to_item, kind, status="tentative"):
    """Inside the caller's transaction. Returns None when the two are already related that way, or are the same."""
    _check(status, STATUSES, "status")
    kind = _clean(kind, "The link")[:80]
    if from_item == to_item or conn.execute(
            "SELECT 1 FROM personal_relations WHERE kind = ? AND ((from_item = ? AND to_item = ?) OR "
            "(from_item = ? AND to_item = ?))", (kind, from_item, to_item, to_item, from_item)).fetchone():
        return None
    rid = db.new_id()
    conn.execute("INSERT INTO personal_relations(id, from_item, to_item, kind, status, created_utc) "
                 "VALUES(?,?,?,?,?,?)", (rid, from_item, to_item, kind, status, db.utc_now()))
    return rid


def relations(conn, item_id):
    return [dict(r) for r in conn.execute("SELECT * FROM personal_relations WHERE from_item = ? OR to_item = ? "
                                          "ORDER BY created_utc", (item_id, item_id))]


# ---------------------------------------------------------------- the two views of a section

def _chunks(text):
    """Splits a long paragraph at sentences (then words) so that whole excerpts can be selected later."""
    if len(text.encode("utf-8")) <= CHUNK_BYTES:
        return [text]
    out, cur = [], ""
    for sentence in re.split(r"(?<=[.!?])\s+|\n", text):
        for piece in ([sentence] if len(sentence.encode("utf-8")) <= CHUNK_BYTES else sentence.split()):
            joined = f"{cur} {piece}".strip()
            if cur and len(joined.encode("utf-8")) > CHUNK_BYTES:
                out.append(cur)
                joined = piece
            cur = joined
    return [x for x in out + [cur] if x]


def body_entries(context):
    """The paragraphs of a context's own text as history entries. IDs come from the text, so an edited paragraph
    is a new entry and an unchanged one keeps its ID."""
    out, seen = [], set()
    when = ""
    for block in re.split(r"\n\s*\n", context.get("body") or ""):
        block = block.strip()
        if not block:
            continue
        m = _STAMP.match(block)
        when = ""
        if m and m[2] in MONTHS:
            try:
                when = date(int(m[3]), MONTHS.index(m[2]) + 1, int(m[1])).isoformat()
                block = block[m.end():].strip()
            except ValueError:
                when = ""
        for part in _chunks(block):
            digest = hashlib.sha256(f"{context['id']}|{when}|{part}".encode()).hexdigest()[:16]
            if digest not in seen:
                seen.add(digest)
                out.append(Entry(f"b{digest}", 1, part, when, source="context"))
    return out


def _day(utc):
    return clock.local(utc).date().isoformat() if utc else ""


def _later(when, told):
    """The day of the last telling when it came at least a month after the note's date, otherwise ""."""
    return told if told and len(when or "") == 10 and (date.fromisoformat(told) - date.fromisoformat(when)).days >= 30 else ""


def source_key(o):
    """The key a note from an End session is stored with. It carries the event the note belongs to: "e1/T1:...", so one
    event is what one commit marked alike, and there is nothing else to keep in step."""
    return f"{o['event']}/{o['key']}" if o.get("event") else o["key"]


def event_of(commit_id, key):
    """The event of a stored note, "" when it stands alone."""
    return f"{commit_id}/{key.split('/', 1)[0]}" if commit_id and "/" in (key or "") else ""


def history(conn, context):
    """Everything kept for a section, oldest first. Entries with an unknown date come before the dated ones, except those from
    a conversation: they stand where they were told (`Entry.order`)."""
    rows = conn.execute(
        "SELECT o.*, (SELECT session_id FROM personal_evidence e WHERE e.record_id = o.id AND e.session_id IS NOT NULL "
        "LIMIT 1) AS session_id, (SELECT MAX(t.created_utc) FROM personal_evidence e JOIN turns t ON t.id = e.turn_id WHERE "
        "e.record_id = o.id) AS told_utc, CASE WHEN o.version > 1 THEN (SELECT MAX(version) FROM personal_revisions r WHERE "
        "r.record_id = o.id AND r.reason = 'correction') END AS corrected, i.category AS kind, n.id AS successor, "
        "(SELECT event_id FROM event_members m WHERE m.observation_id = o.id AND m.status = 'confirmed') AS event_id, COALESCE(n.event_date, n.recorded_utc) AS over, n.event_date IS NULL AS over_told FROM personal_observations o JOIN observation_contexts c ON c.observation_id = o.id "
        "LEFT JOIN personal_items i ON i.id = o.item_id AND i.status IN ('confirmed', 'tentative') "
        "LEFT JOIN personal_observations n ON n.id = o.superseded_by AND n.status IN ('confirmed', 'tentative') "
        "WHERE c.context_id = ? ORDER BY o.recorded_utc, o.rowid", (context["id"],)).fetchall()
    newest = {}                                             # theme -> the date of its latest update
    for r in rows:
        if r["item_id"] and r["stance"] == "clarify" and r["status"] == "confirmed" and r["event_date"]:
            newest[r["item_id"]] = max(newest.get(r["item_id"], ""), r["event_date"])
    found = body_entries(context) + [
        Entry(r["id"], r["version"], r["text"], r["event_date"] or "", r["status"], r["stance"], r["origin"],
              session_id=r["session_id"], event=r["event_id"] or event_of(r["commit_id"], r["source_key"]),
              updated=bool(r["event_date"]) and r["event_date"] < newest.get(r["item_id"], ""), recorded=_day(r["recorded_utc"]),
              again=_later(r["event_date"], _day(r["told_utc"])), theme=r["item_id"] if r["kind"] else "", kind=r["kind"] or "",
              successor=r["successor"] or "", over=(r["over"] if len(r["over"]) <= 10 else _day(r["over"])) if r["successor"] else "",
              corrected=r["corrected"] or 0, told=_day(r["recorded_utc"]) if r["commit_id"] else "",
              over_told=bool(r["successor"] and r["over_told"])) for r in rows]
    return sorted(found, key=lambda e: e.order)


def overview(conn, context):
    """The section's short overview, or None. `stale`: something in the section changed after it was written."""
    row = conn.execute("SELECT * FROM section_views WHERE context_id = ?", (context["id"],)).fetchone()
    if row is None:
        return None
    return {**dict(row), "stale": bool(row["stale"]) or row["through_version"] != context["version"]}


def set_overview(conn, context, text):
    """Saves the user's own overview ("" removes it). It is current until the section changes again."""
    text = (text or "").strip()
    if len(text.encode("utf-8")) > OVERVIEW_BYTES:
        raise ValueError("Keep the overview short: about 90 words")
    with conn:
        if not text:
            conn.execute("DELETE FROM section_views WHERE context_id = ?", (context["id"],))
            return
        conn.execute(
            "INSERT INTO section_views(context_id, overview, through_version, generated_utc) VALUES(?,?,?,?) "
            "ON CONFLICT(context_id) DO UPDATE SET overview = excluded.overview, stale = 0, version = version + 1, "
            "origin = 'user_entry', sources_json = '[]', "
            "through_version = excluded.through_version, generated_utc = excluded.generated_utc",
            (context["id"], text, context["version"], db.utc_now()))


def insert_generated_overview(conn, context, text, sources):
    """Inside the caller's transaction: an overview the sub-agent wrote from the notes `sources` (IDs). It never
    replaces one the user wrote. Returns its version, or None."""
    if len(text.encode("utf-8")) > OVERVIEW_BYTES:
        return None
    row = conn.execute("SELECT origin, version FROM section_views WHERE context_id = ?", (context["id"],)).fetchone()
    if row and row["origin"] == "user_entry":
        return None
    version = row["version"] + 1 if row else 1
    conn.execute("INSERT OR REPLACE INTO section_views(context_id, overview, origin, sources_json, through_version, "
                 "version, generated_utc) VALUES(?,?,'model_inference',?,?,?,?)",
                 (context["id"], text, json.dumps(list(sources)), context["version"], version, db.utc_now()))
    return version


# ---------------------------------------------------------------- what an End session commit added

def observations_in(conn, context_ids):
    """Every observation of these sections, disputed and archived ones included, newest first."""
    ids = list(context_ids)
    if not ids:
        return []
    rows = conn.execute("SELECT DISTINCT o.*, i.category FROM personal_observations o JOIN observation_contexts c ON "
                        f"c.observation_id = o.id LEFT JOIN personal_items i ON i.id = o.item_id WHERE c.context_id IN ({','.join('?' * len(ids))}) "
                        "ORDER BY COALESCE(o.event_date, CASE WHEN o.commit_id IS NOT NULL THEN substr(o.recorded_utc, 1, 10) END, '') DESC, "
                        "o.recorded_utc DESC", ids).fetchall()
    return [{**dict(r), "context_ids": _contexts_of(conn, "observation_contexts", "observation_id", r["id"])}
            for r in rows]


def corrected_wordings(conn, observation_id):
    """Texts of an entry that the user replaced because they were wrong."""
    return [r["old"]["text"] for r in revisions(conn, observation_id) if r["reason"] == "correction" and "text" in r["old"]]


def remove_unchanged(conn, record_type, record_id, assigned=()):
    """For Undo, inside its transaction: removes a record unless the user changed it since. Returns True when it is
    gone, False when it was kept, None when it no longer existed. `assigned`: earlier entries the same commit grouped
    under an item; an item that holds others by now stays."""
    row = conn.execute(f"SELECT version FROM {_TABLES[record_type]} WHERE id = ?", (record_id,)).fetchone()
    if row is None:
        return None
    if row["version"] != 1 and revisions(conn, record_id):      # without any, all that happened to it was undone
        return False
    if record_type == "observation":
        _delete_observation(conn, record_id)
    else:
        members = {r["id"] for r in conn.execute("SELECT id FROM personal_observations WHERE item_id = ?", (record_id,))}
        if members - set(assigned):
            return False
        _mark_stale(conn, _contexts_of(conn, "personal_contexts", "item_id", record_id))
        _erase(conn, "item", record_id)
    return True


def only_in_context(conn, context_id):
    """How many observations and items belong to this section alone (they are deleted with it)."""
    count = 0
    for table, column in (("observation_contexts", "observation_id"), ("personal_contexts", "item_id")):
        count += conn.execute(
            f"SELECT COUNT(*) FROM {table} a WHERE context_id = ? AND NOT EXISTS (SELECT 1 FROM {table} b "
            f"WHERE b.{column} = a.{column} AND b.context_id != a.context_id)", (context_id,)).fetchone()[0]
    return count


def delete_unlinked(conn):
    """Removes records whose last section was deleted, so nothing stays that no page can show."""
    with conn:
        for kind, table, column in (("observation", "observation_contexts", "observation_id"),
                                    ("item", "personal_contexts", "item_id")):
            unfiled = " AND unfiled = 0" if kind == "observation" else ""       # saved without a section on purpose
            rows = conn.execute(f"SELECT id FROM {_TABLES[kind]} WHERE id NOT IN (SELECT {column} FROM {table}){unfiled}")
            for r in rows.fetchall():
                _erase(conn, kind, r["id"])


# ---------------------------------------------------------------- deleting a chat

def from_session(conn, session_id):
    """Observations and items whose only evidence is this chat. The user's own entries aren't derived from it."""
    out = []
    for kind, table in _TABLES.items():
        out += [{"id": r["id"], "type": kind, "text": r["text"] or r["title"]} for r in conn.execute(
            f"SELECT id, text, {'title' if kind == 'item' else 'text AS title'} FROM {table} WHERE origin != "
            "'user_entry' AND id IN (SELECT record_id FROM personal_evidence WHERE session_id = ?) AND id NOT IN "
            "(SELECT record_id FROM personal_evidence WHERE session_id IS NULL OR session_id != ?)",
            (session_id, session_id))]
    return out


def forget_session(conn, session_id, keep_derived, note):
    """Runs inside the deletion's transaction (app/deletion.py)."""
    derived = from_session(conn, session_id)
    if not keep_derived:
        for d in derived:
            if d["type"] == "observation":
                _delete_observation(conn, d["id"])
            else:
                _mark_stale(conn, _contexts_of(conn, "personal_contexts", "item_id", d["id"]))
                _erase(conn, "item", d["id"])
        # What stays because another chat tells it too must not keep, as an earlier version, what only this chat said.
        conn.execute("DELETE FROM personal_revisions WHERE commit_id IS NOT NULL AND record_id IN "
                     "(SELECT record_id FROM personal_evidence WHERE session_id = ?)", (session_id,))
    conn.execute("UPDATE personal_evidence SET session_id = NULL, turn_id = NULL, start_pos = NULL, end_pos = NULL, "
                 "note = ? WHERE session_id = ?", (note, session_id))


def collect(conn):
    """For the ordinary export. Mental State is never part of it."""
    observations = [{**{k: r[k] for k in ("id", "text", "event_date", "precision", "stance", "origin", "status",
                                          "recorded_utc", "superseded_by")}, "event": event_of(r["commit_id"], r["source_key"]),
                     "context_ids": _contexts_of(conn, "observation_contexts", "observation_id", r["id"])}
                    for r in conn.execute("SELECT * FROM personal_observations ORDER BY event_date, recorded_utc")]
    items = [{k: i[k] for k in ("id", "category", "title", "text", "origin", "status", "context_ids")}
             for i in list_items(conn, include_archived=True)]
    overviews = [dict(r) for r in conn.execute("SELECT context_id, overview, generated_utc FROM section_views")]
    return {"observations": observations, "items": items, "overviews": overviews}
