"""Changes to what is built on the user's notes: people, mentions, occasions, periods and connections.

The notes themselves (`app/personal_repo.py`) stay the only place where the user's words are kept. The records here point at a note
and the version of it they rest on. Two things follow from that, and both are done in this module, inside the caller's transaction:

- **One history.** `revise` changes a record, raises its version and writes the earlier values to `personal_revisions`, under the
  ID of the operation (an End session commit or one decision of the user). `undo` takes an operation back: rows it added go, rows
  it changed get their earlier values, and whatever was changed again since stays and is counted.
- **Nothing outlives its source.** `source_changed` runs whenever a note is corrected, taken back, replaced, moved or restored, and
  `source_gone` before one is deleted. What rested on it is checked again by fixed rules or set aside at once, so it can't be found,
  sent or summarised. No model is asked.
"""
import json
import re

from app import db, pattern_sources

TABLES = {"entity": ("entities", "id"), "name": ("entity_names", "id"), "mention": ("mentions", "id"),
          "event": ("event_members", "observation_id"), "period": ("relationship_periods", "id"), "link": ("context_links", "id")}
USABLE = ("confirmed", "tentative")
EVENT = "COALESCE((SELECT event_id FROM event_members m WHERE m.observation_id = {o}.id), CASE WHEN {o}.commit_id IS NOT NULL AND " \
        "instr({o}.source_key, '/') > 0 THEN {o}.commit_id || '/' || substr({o}.source_key, 1, instr({o}.source_key, '/') - 1) END, {o}.id)"


def event_sql(alias="o"):
    """The occasion a note belongs to: one a review gave it, else the group of its End session, else the note alone."""
    return EVENT.format(o=alias)


def row(conn, kind, record_id):
    table, key = TABLES[kind]
    r = conn.execute(f"SELECT * FROM {table} WHERE {key} = ?", (record_id,)).fetchone()
    return dict(r) if r else None


def revise(conn, kind, record_id, changes, op=None, actor="user", reason="status"):
    """Returns the new version, or None when nothing changed or the record is gone."""
    old = row(conn, kind, record_id)
    changes = {k: v for k, v in changes.items() if old and old[k] != v}
    if not changes:
        return None
    table, key = TABLES[kind]
    version = old["version"] + 1
    conn.execute(f"UPDATE {table} SET {', '.join(f'{k} = ?' for k in changes)}, version = ? WHERE {key} = ?",
                 (*changes.values(), version, record_id))
    conn.execute("INSERT INTO personal_revisions(id, record_type, record_id, version, old_json, new_json, reason, commit_id, "
                 "created_utc, actor) VALUES(?,?,?,?,?,?,?,?,?,?)",
                 (db.new_id(), kind, record_id, version, json.dumps({k: old[k] for k in changes}), json.dumps(changes), reason, op,
                  db.utc_now(), actor))
    return version


def _revert(conn, r):
    """Puts back what one revision changed. False: the record was changed again since, so it stays. None: it is gone."""
    now = row(conn, r["record_type"], r["record_id"])
    if now is None:
        return None
    if now["version"] != r["version"]:
        return False
    old = json.loads(r["old_json"])
    table, key = TABLES[r["record_type"]]
    conn.execute(f"UPDATE {table} SET {', '.join(f'{k} = ?' for k in old)}, version = ? WHERE {key} = ?",
                 (*old.values(), r["version"] - 1, r["record_id"]))
    conn.execute("DELETE FROM personal_revisions WHERE id = ?", (r["id"],))
    return True


def undo(conn, op):
    """Takes one operation back. Returns {"done", "kept"}."""
    out = {"done": 0, "kept": 0}
    marks = ",".join("?" * len(TABLES))
    for r in conn.execute(f"SELECT * FROM personal_revisions WHERE commit_id = ? AND record_type IN ({marks}) ORDER BY rowid DESC",
                          (op, *TABLES)).fetchall():
        done = _revert(conn, r)
        out["done" if done else "kept"] += done is not None
    for kind in ("link", "period", "mention", "event", "name", "entity"):
        table, key = TABLES[kind]
        for r in conn.execute(f"SELECT * FROM {table} WHERE commit_id = ?", (op,)).fetchall():
            if r["version"] != 1 or kind == "entity" and _in_use(conn, r["id"]):
                out["kept"] += 1
                continue
            conn.execute(f"DELETE FROM {table} WHERE {key} = ?", (r[key],))
            out["done"] += 1
    # What this operation added to records that were there before.
    links = {r[0] for r in conn.execute("SELECT link_id FROM link_evidence WHERE commit_id = ?", (op,))}
    conn.execute("DELETE FROM link_evidence WHERE commit_id = ?", (op,))
    for i in links:
        check_link(conn, i)
    return out


def _in_use(conn, entity_id):
    return any(conn.execute(f"SELECT 1 FROM {t} WHERE {c} = ? LIMIT 1", (entity_id,)).fetchone() for t, c in (
        ("mentions", "entity_id"), ("relationship_periods", "subject_id"), ("relationship_periods", "object_id"), ("entities", "merged_into")))


# ---------------------------------------------------------------- when a note changes

def said_in(name, text):
    if name == "me":
        return bool(re.search(r"\b(I|me|my|myself|we|us|our)\b", text or "", re.I))
    return bool(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", (text or "").replace("\u2019", "'"), re.I))


def source_changed(conn, observation_id, op=None, same_as=None):
    """A note has a new version, another status, another successor or other sections. `same_as`: the note says again exactly what it
    said in that version (an undo), so whatever rested on it does again."""
    o = conn.execute("SELECT id, text, status, version, superseded_by FROM personal_observations WHERE id = ?", (observation_id,)).fetchone()
    if o is None:
        return
    usable = o["status"] in USABLE
    pattern_sources.changed(conn, observation_id, o["version"], same_as)
    if same_as is not None:
        for table in ("mentions", "entity_names", "period_sources", "link_evidence", "event_members"):
            conn.execute(f"UPDATE {table} SET observation_version = ? WHERE observation_id = ? AND observation_version = ?",
                         (o["version"], observation_id, same_as))
    for m in conn.execute("SELECT id, name, status, observation_version FROM mentions WHERE observation_id = ?", (observation_id,)).fetchall():
        if m["observation_version"] == o["version"]:
            continue
        if said_in(m["name"], o["text"]):          # the correction was about something else: who is meant is as clear as before
            conn.execute("UPDATE mentions SET observation_version = ? WHERE id = ?", (o["version"], m["id"]))
        else:
            revise(conn, "mention", m["id"], {"status": "disputed"}, op, "app")
    for n in conn.execute("SELECT id, name, status, observation_version FROM entity_names WHERE observation_id = ?", (observation_id,)).fetchall():
        if n["observation_version"] != o["version"] and said_in(n["name"], o["text"]):
            conn.execute("UPDATE entity_names SET observation_version = ? WHERE id = ?", (o["version"], n["id"]))
        elif n["observation_version"] != o["version"] or not usable:
            revise(conn, "name", n["id"], {"status": "stale"}, op, "app")
    conn.execute("UPDATE event_members SET observation_version = ? WHERE observation_id = ?", (o["version"], observation_id))
    for r in conn.execute("SELECT period_id FROM period_sources WHERE observation_id = ?", (observation_id,)).fetchall():
        check_period(conn, r["period_id"], op)
    for r in conn.execute("SELECT link_id FROM link_evidence WHERE observation_id = ?", (observation_id,)).fetchall():
        check_link(conn, r["link_id"], op)


def source_gone(conn, observation_id):
    """Right before a note is deleted: what rests on it is set aside. Its own rows go with it."""
    pattern_sources.gone(conn, observation_id)
    periods = [r[0] for r in conn.execute("SELECT period_id FROM period_sources WHERE observation_id = ?", (observation_id,))]
    links = [r[0] for r in conn.execute("SELECT link_id FROM link_evidence WHERE observation_id = ?", (observation_id,))]
    people = {r[0] for r in conn.execute("SELECT entity_id FROM mentions WHERE observation_id = ? AND entity_id IS NOT NULL UNION SELECT "
                                         "entity_id FROM entity_names WHERE observation_id = ?", (observation_id, observation_id))}
    ids = [r[0] for r in conn.execute("SELECT id FROM mentions WHERE observation_id = ? UNION SELECT id FROM entity_names WHERE "
                                      "observation_id = ?", (observation_id, observation_id))]
    for table in ("period_sources", "link_evidence", "mentions", "entity_names", "event_members"):
        conn.execute(f"DELETE FROM {table} WHERE observation_id = ?", (observation_id,))
    # An earlier value of these rows would still say what the deleted note said.
    conn.executemany("DELETE FROM personal_revisions WHERE record_id = ?", [(i,) for i in [*ids, observation_id]])
    for i in periods:
        if conn.execute("SELECT 1 FROM period_sources WHERE period_id = ?", (i,)).fetchone():
            check_period(conn, i)
        else:
            _drop(conn, "period", i)
    for i in links:
        if conn.execute("SELECT 1 FROM link_evidence WHERE link_id = ? AND role = 'support'", (i,)).fetchone():
            check_link(conn, i)
        elif (row(conn, "link", i) or {}).get("status") in ("declined", "blocked"):
            revise(conn, "link", i, {"scope": ""}, actor="app")           # the decision stays, its wording goes
            conn.execute("DELETE FROM personal_revisions WHERE record_id = ?", (i,))
        else:
            _drop(conn, "link", i)
    for i in people:                                                      # a person nothing tells of any more
        if not _in_use(conn, i) and not conn.execute("SELECT 1 FROM entity_names WHERE entity_id = ?", (i,)).fetchone():
            _drop(conn, "entity", i)


def _drop(conn, kind, record_id):
    table, key = TABLES[kind]
    conn.execute("DELETE FROM personal_revisions WHERE record_id = ?", (record_id,))
    conn.execute(f"DELETE FROM {table} WHERE {key} = ?", (record_id,))


def _set_aside(conn, kind, record_id, valid, active, aside, op):
    """Moves a record out of use when its evidence no longer holds, and back when exactly that evidence holds again."""
    now = row(conn, kind, record_id)
    if now is None:
        return
    if not valid and now["status"] in active:
        revise(conn, kind, record_id, {"status": aside}, op, "app")
    elif valid and now["status"] == aside:
        last = conn.execute("SELECT * FROM personal_revisions WHERE record_id = ? AND actor = 'app' ORDER BY version DESC, rowid DESC LIMIT 1",
                            (record_id,)).fetchone()
        if last and _revert(conn, last) is False and kind == "link":        # more was found out about it since: ask again
            revise(conn, kind, record_id, {"status": "proposed"}, op, "app")


def check_period(conn, period_id, op=None):
    valid = conn.execute(
        "SELECT COUNT(*) = SUM(o.version = s.observation_version AND o.status IN ('confirmed', 'tentative')) FROM period_sources s JOIN "
        "personal_observations o ON o.id = s.observation_id WHERE s.period_id = ?", (period_id,)).fetchone()[0]
    _set_aside(conn, "period", period_id, bool(valid), ("tentative", "confirmed"), "stale", op)


NEEDED_EVENTS, NEEDED_SESSIONS = 2, 2       # for a connection the user never stated themself


def link_support(conn, link_id, role="support"):
    """[(event, session or commit, observation ID)] of the notes that still bear a connection out: the version that was reviewed,
    not taken back or replaced, and still filed under both sides together with the rest of its occasion."""
    link = row(conn, "link", link_id)
    rows = conn.execute(
        f"SELECT o.id, {event_sql()} AS event, COALESCE(o.commit_id, o.id) AS told, (SELECT group_concat(c.context_id) FROM observation_contexts c "
        "WHERE c.observation_id = o.id AND c.context_id IN (?, ?)) AS sides FROM link_evidence e JOIN personal_observations o ON "
        "o.id = e.observation_id WHERE e.link_id = ? AND e.role = ? AND o.version = e.observation_version AND o.status IN ('confirmed', "
        "'tentative') AND o.superseded_by IS NULL ORDER BY o.id", (link["a_id"], link["b_id"], link_id, role)).fetchall() if link else []
    sides = {}
    for r in rows:
        sides.setdefault(r["event"], set()).update((r["sides"] or "").split(","))
    return [(r["event"], r["told"], r["id"]) for r in rows if {link["a_id"], link["b_id"]} <= sides[r["event"]]]


def enough(support, direct):
    """One occasion is enough where the user said it themself, otherwise two from different conversations."""
    if direct:
        return bool(support)
    return len({e for e, _, _ in support}) >= NEEDED_EVENTS and len({t for _, t, _ in support}) >= NEEDED_SESSIONS


def check_link(conn, link_id, op=None):
    link = row(conn, "link", link_id)
    if link:
        _set_aside(conn, "link", link_id, enough(link_support(conn, link_id), link["direct"]), ("active", "proposed"), "suspended", op)
