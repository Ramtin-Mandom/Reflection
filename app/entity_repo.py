"""People, organizations and projects with an identity of their own, the occasions notes belong to, and what was true for how long.

A note says "Tom". Who that is, is a decision: a mention stays unresolved until the user says so in "Review people", and nothing
depends on it before. A name only suggests candidates; it never merges two people, gives anybody a role or opens notes about
another one of that name. Every name and role of a person points at the note it comes from, so it disappears with it.

An occasion is one happening, however often it was told. Notes of one End session share one by their source key
(`app/events.py`); a review can join notes of different sessions, or part them again.

A period says from when to when something held between two people or things, as far as the user said it. An open end is unknown,
not "until today". Every decision here is one operation that `app/ledger.py` can take back.
"""
import json
import re
from dataclasses import dataclass, field

from app import db, ledger, personal_repo

TYPES = ("person", "organization", "project", "object")
NAME_CHARS, ROLE_CHARS = 60, 60
SELF = "me"
_TITLES = {"mrs", "miss", "herr", "frau", "doctor", "professor", "prof", "the"}
_MYSELF = re.compile(r"^(i|me|myself|the user|user|self)$", re.I)


def clean_name(name):
    name = re.sub(r"\s+", " ", name or "").strip()[:NAME_CHARS]
    if not name:
        raise ValueError("A person needs a name")
    return name


def is_self(name):
    return bool(_MYSELF.match((name or "").strip()))


def self_entity(conn, op=None):
    """The user as a participant, so that "Elena felt ashamed and I felt calm" has two different subjects."""
    found = conn.execute("SELECT id FROM entities WHERE type = 'self'").fetchone()
    return found[0] if found else _insert_entity(conn, "self", SELF, None)


def _insert_entity(conn, kind, name, op):
    eid, now = db.new_id(), db.utc_now()
    conn.execute("INSERT INTO entities(id, type, name, status, commit_id, created_utc, updated_utc) VALUES(?,?,?,'confirmed',?,?,?)",
                 (eid, kind, clean_name(name), op, now, now))
    return eid


# ---------------------------------------------------------------- mentions

def insert_mention(conn, observation_id, name, kind="person", role="", detail=None, suggested=None, op=None):
    """Inside the caller's transaction: somebody or something a note speaks of. `detail`: a stated relationship ({"kind", "from",
    "until", "words"}). `suggested`: who it may be. The user themself needs no review."""
    o = conn.execute("SELECT version FROM personal_observations WHERE id = ?", (observation_id,)).fetchone()
    mine, role = is_self(name), re.sub(r"\s+", " ", role or "").strip()[:ROLE_CHARS]
    name = SELF if mine else clean_name(name)
    if o is None or conn.execute("SELECT 1 FROM mentions WHERE observation_id = ? AND name = ? AND role = ?", (observation_id, name, role)).fetchone():
        return None
    mid = db.new_id()
    conn.execute("INSERT INTO mentions(id, observation_id, observation_version, name, type, role, detail, entity_id, suggested_id, status, "
                 "commit_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                 (mid, observation_id, o["version"], name, "self" if mine else kind if kind in TYPES else "person", role,
                  json.dumps(detail) if detail else "", self_entity(conn) if mine else None, None if mine else suggested,
                  "confirmed" if mine else "suggested" if suggested else "unresolved", op))
    return mid


def mentions(conn, where="1", values=()):
    """Mentions with their note, oldest note first."""
    return [dict(r) for r in conn.execute(
        f"SELECT m.*, o.text, o.event_date, o.recorded_utc, o.status AS note_status, {ledger.event_sql()} AS event FROM mentions m JOIN "
        f"personal_observations o ON o.id = m.observation_id WHERE {where} ORDER BY COALESCE(o.event_date, o.recorded_utc), o.rowid, m.rowid", values)]


def to_review(conn):
    """What only the user can decide: [{"name", "type", "mentions", "candidates"}], one group per name."""
    groups = {}
    for m in mentions(conn, "m.status IN ('unresolved', 'suggested', 'disputed') AND o.status IN ('confirmed', 'tentative')"):
        groups.setdefault((m["name"].lower(), m["type"]), []).append(m)
    out = []
    for (name, kind), rows in groups.items():
        found = {p.id: p for p in people(conn).values() if any(n.lower() == name for n in p.names)}
        for m in rows:
            if m["suggested_id"] and m["suggested_id"] not in found and (p := people(conn).get(m["suggested_id"])):
                found[p.id] = p
        out.append({"name": rows[0]["name"], "type": kind, "mentions": rows, "candidates": list(found.values())})
    return sorted(out, key=lambda g: (-len(g["mentions"]), g["name"].lower()))


# ---------------------------------------------------------------- people

@dataclass
class Person:
    """Somebody or something with an identity, as far as notes that may be used tell of it."""
    id: str
    type: str
    name: str
    version: int = 1
    names: set = field(default_factory=set)
    roles: dict = field(default_factory=dict)       # role -> observation ID it comes from
    notes: set = field(default_factory=set)

    @property
    def known_as(self):
        """A short way to tell this one from another of the same name."""
        return ", ".join(list(self.roles)[:2])


def people(conn, usable=None):
    """{entity ID: Person} of the confirmed identities. `usable(observation_id)`: whether a note may be used; names and roles that
    rest on another one are left out, and so is everybody only such notes tell of."""
    ok = usable or (lambda oid: True)
    out = {r["id"]: Person(r["id"], r["type"], r["name"], r["version"]) for r in conn.execute(
        "SELECT * FROM entities WHERE status != 'archived' AND merged_into IS NULL ORDER BY name, rowid")}
    for r in conn.execute("SELECT entity_id, name, kind, observation_id FROM entity_names WHERE status = 'confirmed' ORDER BY rowid"):
        p = out.get(r["entity_id"])
        if p and (r["observation_id"] is None and usable is None or r["observation_id"] and ok(r["observation_id"])):
            if r["kind"] == "role":
                p.roles.setdefault(r["name"], r["observation_id"])
            else:
                p.names.add(r["name"])
    for r in conn.execute("SELECT entity_id, observation_id, name FROM mentions WHERE status = 'confirmed' AND entity_id IS NOT NULL"):
        p = out.get(r["entity_id"])
        if p and ok(r["observation_id"]):
            p.notes.add(r["observation_id"])
            p.names |= {r["name"]} - {SELF}
    return {i: p for i, p in out.items() if usable is None or p.notes} if usable else out


def may_be(mention, person):
    """Whether a new mention ({"name", "role"}) is worth asking about for this person: by a name or a role, never more than a question."""
    name = mention["name"].lower()
    words = set(name.split())
    return any(name == n.lower() or words & {w for w in n.lower().split() if len(w) > 2 and w not in _TITLES} for n in person.names) \
        or bool(mention.get("role")) and mention["role"].lower() in {r.lower() for r in person.roles}


def assign(conn, mention_ids, entity_id=None, name=None):
    """The user says who these mentions are: `entity_id`, or a new person called `name`. Returns (operation ID, entity ID)."""
    op, ids = db.new_id(), list(dict.fromkeys(mention_ids))
    with conn:
        rows = [m for m in (ledger.row(conn, "mention", i) for i in ids) if m]
        if not rows:
            raise ValueError("These mentions no longer exist")
        if entity_id is None:
            entity_id = _insert_entity(conn, rows[0]["type"] if rows[0]["type"] in TYPES else "person", name or rows[0]["name"], op)
        elif (e := ledger.row(conn, "entity", entity_id)) is None or e["merged_into"]:
            raise ValueError("This person no longer exists")
        for m in rows:
            _assign(conn, m, entity_id, op)
    return op, entity_id


def _assign(conn, m, entity_id, op):
    ledger.revise(conn, "mention", m["id"], {"entity_id": entity_id, "status": "confirmed", "suggested_id": None}, op)
    _forget_names(conn, m, op, entity_id)
    for kind, value in (("name", m["name"]), ("role", _lasting(m["role"]))):
        if value and not conn.execute("SELECT 1 FROM entity_names WHERE entity_id = ? AND name = ? AND kind = ? AND observation_id = ?",
                                      (entity_id, value, kind, m["observation_id"])).fetchone():
            conn.execute("INSERT INTO entity_names(id, entity_id, name, kind, observation_id, observation_version, commit_id) VALUES(?,?,?,?,?,?,?)",
                         (db.new_id(), entity_id, value, kind, m["observation_id"], m["observation_version"], op))
    said = json.loads(m["detail"]) if m["detail"] else None
    if said and said.get("kind"):
        _add_period(conn, entity_id, said, m, op)


# "lender" says what somebody did on one occasion; "chemistry teacher" who they are.
_ON_ONE_OCCASION = re.compile(r"\b(lender|borrower|giver|receiver|speaker|listener|caller|guest|host|witness|felt|feels|owner|sender|helper|buyer|seller)\b", re.I)


def _lasting(role):
    return "" if _ON_ONE_OCCASION.search(role or "") else role


def _forget_names(conn, m, op, keep=None):
    """A name or role that rested on this mention's note no longer describes another person."""
    for r in conn.execute("SELECT id FROM entity_names WHERE observation_id = ? AND entity_id != ? AND name IN (?, ?)",
                          (m["observation_id"], keep or "", m["name"], m["role"])).fetchall():
        ledger.revise(conn, "name", r["id"], {"status": "stale"}, op)


def release(conn, mention_ids, status="unresolved"):
    """"Decide later", or "I'm not sure any more" (disputed): the mentions belong to nobody until the user decides."""
    op = db.new_id()
    with conn:
        for i in mention_ids:
            if m := ledger.row(conn, "mention", i):
                _release(conn, m, status, op)
    return op


def _release(conn, m, status, op):
    ledger.revise(conn, "mention", m["id"], {"entity_id": None, "suggested_id": m["entity_id"] or m["suggested_id"], "status": status}, op)
    _forget_names(conn, m, op)
    _recheck_periods(conn, m["observation_id"], op)


def _recheck_periods(conn, observation_id, op):
    for r in conn.execute("SELECT p.id FROM relationship_periods p JOIN period_sources s ON s.period_id = p.id WHERE s.observation_id = ? AND "
                          "p.status IN ('tentative', 'confirmed') AND NOT EXISTS (SELECT 1 FROM mentions m WHERE m.observation_id = s.observation_id "
                          "AND m.entity_id IN (p.subject_id, p.object_id) AND m.name != ?)", (observation_id, SELF)).fetchall():
        ledger.revise(conn, "period", r["id"], {"status": "disputed"}, op)


def split(conn, entity_id, mention_ids, name=None):
    """These mentions are somebody else. Only they move; what is ambiguous stays where it is. Returns (operation ID, new entity ID)."""
    own = {m["id"] for m in mentions(conn, "m.entity_id = ?", (entity_id,))}
    ids = [i for i in mention_ids if i in own]
    if not ids or len(ids) == len(own):
        raise ValueError("Choose some of the mentions, not none or all of them")
    op = db.new_id()
    with conn:
        rows = [ledger.row(conn, "mention", i) for i in ids]
        new = _insert_entity(conn, rows[0]["type"] if rows[0]["type"] in TYPES else "person", name or rows[0]["name"], op)
        for m in rows:
            _assign(conn, m, new, op)
            _recheck_periods(conn, m["observation_id"], op)
    return op, new


def merge(conn, keep, other):
    """Two identities are the same person. The other one stays as an empty, hidden record, so that this can be undone."""
    if keep == other:
        raise ValueError("Choose two different people")
    op = db.new_id()
    with conn:
        a, b = ledger.row(conn, "entity", keep), ledger.row(conn, "entity", other)
        if not a or not b or a["merged_into"] or b["merged_into"] or "self" in (a["type"], b["type"]):
            raise ValueError("These two can't be put together")
        for m in conn.execute("SELECT id FROM mentions WHERE entity_id = ?", (other,)).fetchall():
            ledger.revise(conn, "mention", m["id"], {"entity_id": keep}, op)
        for n in conn.execute("SELECT id FROM entity_names WHERE entity_id = ?", (other,)).fetchall():
            ledger.revise(conn, "name", n["id"], {"entity_id": keep}, op)
        for column, across in (("subject_id", "object_id"), ("object_id", "subject_id")):
            for p in conn.execute(f"SELECT * FROM relationship_periods WHERE {column} = ?", (other,)).fetchall():
                ledger.revise(conn, "period", p["id"], {"status": "disputed"} if p[across] == keep else {column: keep}, op)
        ledger.revise(conn, "entity", other, {"merged_into": keep}, op)
    return op


def rename(conn, entity_id, name):
    op = db.new_id()
    with conn:
        ledger.revise(conn, "entity", entity_id, {"name": clean_name(name)}, op)
    return op


def undo(conn, op):
    with conn:
        return ledger.undo(conn, op)


def confuse(conn, text, op):
    """Inside the caller's transaction: "I may have mixed up the two Toms". For every name in the text that several people have, who is
    meant is open again. Returns how many mentions that concerns."""
    by_name = {}
    for m in mentions(conn, "m.status = 'confirmed' AND m.type != 'self'"):
        if ledger.said_in(m["name"], text) or ledger.said_in(m["name"] + "s", text):
            by_name.setdefault(m["name"].lower(), []).append(m)
    rows = [m for found in by_name.values() if len({m["entity_id"] for m in found}) > 1 for m in found]
    for m in rows:
        _release(conn, m, "disputed", op)
    return len(rows)


# ---------------------------------------------------------------- occasions

def event_of(conn, observation_id):
    r = conn.execute(f"SELECT {ledger.event_sql()} FROM personal_observations o WHERE o.id = ?", (observation_id,)).fetchone()
    return r[0] if r else None


def event_notes(conn, event_id):
    return [r[0] for r in conn.execute(f"SELECT o.id FROM personal_observations o WHERE {ledger.event_sql()} = ? ORDER BY o.recorded_utc, o.rowid",
                                       (event_id,))]


def join_event(conn, observation_id, other_id, status="confirmed", op=None):
    """Inside the caller's transaction: both notes tell of one occasion. It keeps the ID of the occasion that was there first, so
    nothing that points at it breaks. Never by itself: only for a reviewed proposal ("tentative") or the user's own decision."""
    event = event_of(conn, other_id)
    if event is None or observation_id == other_id:
        return None
    for oid in (*([] if ledger.row(conn, "event", other_id) else [other_id]), observation_id):
        _place(conn, oid, event, status if oid == observation_id else "confirmed", op)
    return event


def _place(conn, observation_id, event, status, op):
    if ledger.row(conn, "event", observation_id):
        ledger.revise(conn, "event", observation_id, {"event_id": event, "status": status}, op)
        return
    version = conn.execute("SELECT version FROM personal_observations WHERE id = ?", (observation_id,)).fetchone()
    if version:
        conn.execute("INSERT INTO event_members(observation_id, event_id, observation_version, status, commit_id) VALUES(?,?,?,?,?)",
                     (observation_id, event, version[0], status, op))


def part_event(conn, observation_id):
    """The user says that this note tells of another occasion. Returns the operation ID."""
    op = db.new_id()
    with conn:
        _place(conn, observation_id, f"own-{db.new_id()}", "confirmed", op)
        for r in conn.execute("SELECT link_id FROM link_evidence WHERE observation_id = ?", (observation_id,)).fetchall():
            ledger.check_link(conn, r["link_id"], op)
    return op


def settle_event(conn, observation_id, same):
    """The user answers a proposed match of two occasions."""
    if not same:
        return part_event(conn, observation_id)
    op = db.new_id()
    with conn:
        ledger.revise(conn, "event", observation_id, {"status": "confirmed"}, op)
    return op


def events_to_review(conn):
    """[{"note", "others"}]: notes a review proposed to belong to an occasion that was told before."""
    out = []
    for r in conn.execute("SELECT m.observation_id, m.event_id FROM event_members m JOIN personal_observations o ON o.id = m.observation_id "
                          "WHERE m.status = 'tentative' AND o.status IN ('confirmed', 'tentative') ORDER BY o.recorded_utc").fetchall():
        others = [personal_repo.observation(conn, i) for i in event_notes(conn, r["event_id"]) if i != r["observation_id"]]
        out.append({"note": personal_repo.observation(conn, r["observation_id"]), "others": others})
    return out


# ---------------------------------------------------------------- periods

def _add_period(conn, entity_id, said, m, op):
    """What the user said about how long something held. A period with other dates is another period, also between the same two."""
    me = self_entity(conn, op)
    start, end = said.get("from") or None, said.get("until") or None
    found = conn.execute("SELECT id FROM relationship_periods WHERE subject_id = ? AND object_id = ? AND kind = ? AND start_date IS ? AND "
                         "end_date IS ? AND status IN ('tentative', 'confirmed')", (entity_id, me, said["kind"], start, end)).fetchone()
    pid = found[0] if found else db.new_id()
    if not found:
        conn.execute("INSERT INTO relationship_periods(id, subject_id, kind, object_id, start_date, end_date, time_text, status, commit_id, "
                     "recorded_utc) VALUES(?,?,?,?,?,?,?,'confirmed',?,?)",
                     (pid, entity_id, said["kind"], me, start, end, (said.get("words") or "")[:120], op, db.utc_now()))
    conn.execute("INSERT OR REPLACE INTO period_sources(period_id, observation_id, observation_version) SELECT ?, id, version FROM "
                 "personal_observations WHERE id = ?", (pid, m["observation_id"]))


def periods(conn, entity_id=None):
    where, values = ("WHERE p.subject_id = ?", (entity_id,)) if entity_id else ("", ())
    return [dict(r) for r in conn.execute(
        f"SELECT p.*, e.name AS subject FROM relationship_periods p JOIN entities e ON e.id = p.subject_id {where} "
        "ORDER BY COALESCE(p.start_date, p.end_date, '9999'), p.recorded_utc", values)]


def held_on(period, day):
    """Whether something held on a day ("2026-05" or "2026-05-31"): True, False, or None when the user never said. An end nobody
    stated proves nothing about later, and a start nobody stated nothing about earlier."""
    start, end = period["start_date"] or "", period["end_date"] or ""
    if start and day[:len(start)] < start[:len(day)] or end and day[:len(end)] > end[:len(day)]:
        return False
    return True if start and end else day[:len(start)] == start[:len(day)] if start else day[:len(end)] == end[:len(day)] if end else None


def period_label(p):
    a, b = (personal_repo.date_label(d) if d else "" for d in (p["start_date"], p["end_date"]))
    when = f"{a} to {b}" if a and b else f"from {a}, end not stated" if a else f"until {b}, start not stated" if b else "no dates stated"
    return f"{p['kind']}: {when}"
