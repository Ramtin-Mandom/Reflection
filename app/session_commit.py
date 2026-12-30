"""End session as a commit: what the session added, written in one step that can be undone.

`app/session_flow.py` gets the user's permission, asks the sub-agent and collects a `Draft` from the checked answers
(`app/session_extract.py`). `apply` writes it in one transaction: dated observations linked to the user's sections,
reports for the Mental State timeline, a note per goal and milestones that are met, generated overviews, the session's
log and its summary. Nothing is approved item by item: what the user said is stored as said, the sub-agent's own
readings stay "not confirmed". An earlier entry changes only where the user corrected it or took it back in so many words; what
it said before stays as a revision.

- The commit has its ID before anything is written, so a repeated `apply` changes nothing.
- The record (`session_commits.record_json`) holds IDs, not copies of the text, so a deleted entry doesn't live on
  in it. Goal notes and milestones keep the short titles the summary page shows.
- `undo` reverses the latest commit: records the user changed since stay and are named. The summary stays too.
- Commits of earlier versions added paragraphs to the contexts' text; `undo` can still take those back.

Suggestions from the chat that nobody confirmed are closed by the commit and listed in its record.
"""
import json
from dataclasses import dataclass, field

from app import clock, contexts_repo, corrections, db, entity_repo, goals_repo, ledger, links_repo, matching, mental_repo, pattern_repo, personal_repo, reorganize
from app import proposals as proposals_mod
from app import validation

SESSION_ONLY_NOTE = "From a session-only chat; the source is not kept."


@dataclass
class Draft:
    summary: str = ""
    goals: list = field(default_factory=list)          # [{"goal_id", "name", "note", "met": [milestone IDs]}]
    observations: list = field(default_factory=list)   # session_extract.parse_observations, with "action"/"with"
    feelings: list = field(default_factory=list)       # session_extract.parse_feelings / chosen_feelings
    overviews: list = field(default_factory=list)      # [{"context_id", "text", "sources"}]
    links: list = field(default_factory=list)          # session_extract.read_links: proposals about connections of contexts
    structure: object = None                           # an accepted `reorganize.Plan`
    looked: dict = field(default_factory=dict)         # ... or the context whose organization was looked at and stays: {"context_id", "name", "kind"}
    log: dict = field(default_factory=dict)            # topics, insights, strategies, questions
    jobs: dict = field(default_factory=dict)           # purpose -> done, skipped, failed: what the log is based on
    checks: dict = field(default_factory=dict)         # purpose -> validation.Outcome
    omitted_turns: int = 0
    deferred: int = 0                                  # overviews that didn't fit this time; those sections show their notes
    commit_id: str = field(default_factory=db.new_id)

    @property
    def left_out(self):
        """How many observations and feelings of the answers are not in the draft."""
        return sum(self.checks[k].rejected for k in ("observations", "feelings") if k in self.checks)

    def is_empty(self):
        return not (self.summary or self.goals or self.observations or self.feelings or self.overviews)


def add_reported_milestones(draft, user_texts, goals):
    """A milestone the model left out is still marked met when both checks agree: a user message reports it
    done (`matching.reported_milestones`) and the model's own summary or note for that goal names it.
    One without the other is not enough ("my sister booked a trip" doesn't complete "Book the exam").
    Changes `draft` in place and returns it."""
    catalog = matching.build_catalog(goals, [])
    by_goal = {g["goal_id"]: g for g in draft.goals}
    for text in user_texts:
        for label in matching.reported_milestones(text, catalog):
            m = catalog.labels[label]
            entry = by_goal.get(m["goal_id"])
            if m["status"] != "open" or (entry and m["id"] in entry["met"]):
                continue
            evidence = draft.summary + " " + (entry["note"] if entry else "")
            if catalog.score(label, evidence) < matching.STRONG:
                continue
            if entry is None:
                name = catalog.names[catalog.label_for(m["goal_id"])]
                entry = by_goal[m["goal_id"]] = {"goal_id": m["goal_id"], "name": name, "note": "", "met": []}
                draft.goals.append(entry)
            entry["met"].append(m["id"])
    return draft


# ---------------------------------------------------------------- writing it

class CommitConflict(Exception):
    """The session changed (returned to the chat, deleted) since the draft was made; nothing was written."""
    code = validation.COMMIT_CONFLICT


def apply(store, session_conn, session_id, revision, draft, today=None):
    """Writes the commit in one transaction on `store` and closes the session on `session_conn` (the same connection
    for saved chats, the in-memory one for session-only chats: that one is committed right after the disk, since two
    databases can't share a transaction). If closing the chat fails after the disk was written, a receipt on the disk says so, and
    a repeated call only closes it. Repeating a written commit changes nothing. Returns the stored record."""
    today = today or clock.today().isoformat()
    if session_conn.execute("SELECT 1 FROM session_commits WHERE id = ?", (draft.commit_id,)).fetchone():
        return latest(session_conn, session_id)             # this commit was already written
    session = session_conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if session is None or session["state"] != "ended" or session["revision"] != revision:
        raise CommitConflict("the session changed since the summary was made")
    if (left := _receipt(store, draft.commit_id)) is not None:      # saved before, and only closing the chat in memory failed
        with session_conn:
            _close(session_conn, session, draft, left)
        _settle(store, draft.commit_id)
        return latest(session_conn, session_id)
    session_only = session["persistence"] == "session_only"
    source = {"session_id": None if session_only else session_id, "note": SESSION_ONLY_NOTE if session_only else ""}
    record = {"contexts": [], "notes": [], "milestones": [], "skipped": [], "unconfirmed": [], "observations": [],
              "items": [], "assigned": [], "relations": [], "evidence": [], "corrected": [], "replaced": [], "feelings": [], "overviews": [],
              "jobs": dict(draft.jobs), "left_out": draft.left_out, "omitted_turns": draft.omitted_turns,
              "held": [], "mentions": 0, "occasions": 0, "reopened": 0, "links": 0, "structure": {}, "deferred": draft.deferred, "unresolved": [], "checks": {k: c.to_json() for k, c in draft.checks.items()}}
    checks = validation.Outcome(len(draft.observations))
    same_db = store is session_conn
    store.execute("BEGIN IMMEDIATE")
    try:
        if not same_db:
            session_conn.execute("BEGIN")
        added = {}
        for o in draft.observations:
            _add_observation(store, o, draft.commit_id, source, record, added, checks)
        for e in draft.feelings:
            _add_feeling(store, e, draft.commit_id, source["session_id"], record)
        _add_goals(store, draft.goals, today, source, record)
        for v in draft.overviews:
            context = contexts_repo.get_context(store, v["context_id"])
            sources = [added.get(s, s) for s in v["sources"]]
            version = personal_repo.insert_generated_overview(store, context, v["text"], sources) if context else None
            if version:
                record["overviews"].append({"context_id": context["id"], "version": version})
        for x in draft.links:
            _add_link(store, x, draft.commit_id, added, record)
        _organize(store, draft, added, record)
        record["checks"]["commit"] = checks.to_json()
        _close(session_conn, session, draft, record)
        if not same_db:
            store.execute("INSERT INTO commit_receipts(commit_id, record_json, created_utc) VALUES(?,?,?)",
                          (draft.commit_id, json.dumps(record), db.utc_now()))
        store.execute("COMMIT")
        if not same_db:
            session_conn.execute("COMMIT")
            _settle(store, draft.commit_id)
    except Exception:
        for c in (store,) if same_db else (store, session_conn):
            if c.in_transaction:
                c.execute("ROLLBACK")
        raise
    return latest(session_conn, session_id)


def _add_link(store, x, commit_id, added, record):
    """What the comparison found out about one connection. A proposal is only shown once enough notes bear it out, and only the user
    puts a connection into use."""
    good, bad = ([i for i in (added.get(k, k) for k in x[side]) if personal_repo.observation(store, i)] for side in ("support", "contrary"))
    link = links_repo.get(store, x["link"]) if x["link"] else None
    if x["link"] and link is None:
        return
    if x["verdict"] == "support" and link:
        links_repo.support(store, link["id"], good, commit_id)
        return
    if x["verdict"] in ("challenge", "narrow") and link and bad:
        links_repo.challenge(store, link["id"], bad, commit_id)
    if x["verdict"] in ("propose", "narrow"):
        before = [i for i, *_ in ledger.link_support(store, link["id"])] if link and x["verdict"] == "narrow" else []
        made = links_repo.propose(store, x["a"], x["b"], x["scope"], good or before, bad, x["direct"], commit_id)
        record["links"] += bool(made) and links_repo.get(store, made)["status"] == "proposed"


def _organize(store, draft, added, record):
    """The accepted change of the organization, or nothing of it when something it was about changed since: the rest of the session is
    saved in any case."""
    if draft.looked:
        if contexts_repo.get_context(store, draft.looked["context_id"]):
            reorganize.settle(store, draft.looked["context_id"])
        record["structure"] = dict(draft.looked)
    if draft.structure is None:
        return
    plan = draft.structure
    record["structure"] = {"kind": plan.kind, "context_id": plan.branch.context_id, "name": plan.branch.name}
    store.execute("SAVEPOINT organization")
    try:
        done = reorganize.apply(store, plan, draft.commit_id, added)
        record["structure"].update(moved=len({m[0] for m in done["moved"]}), created=done["created"])
    except (personal_repo.Conflict, contexts_repo.ContextConflict):
        store.execute("ROLLBACK TO organization")
        record["structure"]["kind"] = "changed"
    store.execute("RELEASE organization")


def _receipt(store, commit_id):
    row = store.execute("SELECT record_json FROM commit_receipts WHERE commit_id = ?", (commit_id,)).fetchone()
    return json.loads(row[0]) if row else None


def _settle(store, commit_id):
    """The chat in memory is closed too: its receipt has done its work."""
    with store:
        store.execute("DELETE FROM commit_receipts WHERE commit_id = ?", (commit_id,))


def _add_observation(store, o, commit_id, source, record, added, checks):
    """Stores one new observation, or only its source when it repeats an entry word for word. `added` maps its key to
    the entry's ID, for overviews that cite it. A context that was renamed since is still the same one; one that was deleted
    takes no entry, and an entry that thereby misses a context it was meant for is counted (`checks`)."""
    contexts = [c for c in o["context_ids"] if contexts_repo.get_context(store, c)]
    if not contexts and o["context_ids"]:
        record["skipped"].append("an entry whose context was deleted")
        checks.reject(validation.STALE)
        return
    checks.accepted += 1
    gone = len(o["context_ids"]) - len(contexts)
    checks.partially_resolved += bool(gone)
    checks.unresolved.update({validation.STALE: gone} if gone else {})
    turn = o["turn_id"] if source["session_id"] else None
    where = {"start": o["start"], "end": o["end"]} if turn else {}
    old = personal_repo.observation(store, o["with"]["id"]) if o.get("with") else None
    mended = bool(old) and any(c["id"] == old["id"] for c in record["corrected"])
    if mended and o["action"] in ("same", "ignore", "correct", "retract"):
        old = {**old, "version": o["with"]["version"], "status": "confirmed"}       # this commit itself changed it a moment ago
    if old and (old["version"] != o["with"]["version"] or old["status"] in ("disputed", "archived")):
        old = None                                          # changed since it was compared: the new entry stands alone
        if o["action"] in ("correct", "retract"):           # ... unless it only says what was wrong: that waits for the user, unused
            checks.unresolved.update({validation.STALE: 1})
            o, contexts = {**o, "status": "tentative", "who": []}, []
            record["held"].append(o["key"])
    if old and o["action"] in ("correct", "retract"):
        if not mended:
            _mend(store, old, o, commit_id, record)
        o = {**o, "action": "same"}
    if old and o["action"] in ("same", "ignore"):
        if not (turn and personal_repo.has_evidence(store, old["id"], turn, **where)):       # two notes of one sentence
            record["evidence"].append(personal_repo.add_evidence(store, "observation", old["id"], source["session_id"],
                                                                 turn, note=source["note"], **where))
        added[o["key"]] = old["id"]
        return
    item = None
    if old:
        item = old["item_id"]
        if item is None:
            item = _new_item(store, o if o["action"] != "relate" else {**o, "title": old["text"][:60]},
                             old["context_ids"], source, record)
            personal_repo.assign_item(store, old["id"], item)
            record["assigned"].append(old["id"])
        if o["action"] == "relate":
            other, item = item, _new_item(store, o, contexts, source, record)
            relation = personal_repo.insert_relation(store, item, other, "connected by the user")
            if relation:
                record["relations"].append(relation)
    oid = personal_repo.insert_observation(
        store, contexts, o["text"], o["date"], o["origin"], o["status"], o["stance"], item, commit_id, personal_repo.source_key(o),
        source["session_id"], turn, note=source["note"], topic=o.get("topic", ""), **where)
    for other, start, end in o.get("also", ()) if turn else ():      # the same fact, told at another place too
        personal_repo.add_evidence(store, "observation", oid, source["session_id"], other, start=start, end=end)
    if old and o["action"] == "supersede":
        personal_repo.supersede(store, old["id"], oid)      # undone with the new entry itself
        record["replaced"].append(old["id"])
    added[o["key"]] = oid
    for w in o.get("who", ()):
        kept = entity_repo.insert_mention(store, oid, w["name"], w["kind"], w["role"], w["period"], w.get("suggested"), commit_id)
        record["mentions"] += bool(kept) and w["name"] != entity_repo.SELF
    if o.get("mixed_up"):
        record["reopened"] += entity_repo.confuse(store, o["text"], commit_id)
    if o.get("joins") and contexts and entity_repo.event_of(store, o["joins"]) not in (None, entity_repo.event_of(store, oid)):
        record["occasions"] += bool(entity_repo.join_event(store, oid, o["joins"], "tentative", commit_id))
    if oid not in record["observations"]:
        record["observations"].append(oid)
        if o["key"] in record["held"]:
            record["held"][record["held"].index(o["key"])] = oid
        if o.get("unresolved") or gone:                     # it is not in every section it was meant for
            record["unresolved"].append({"id": oid, "references": o.get("unresolved", 0) + gone})


def _mend(store, old, o, commit_id, record):
    """The entry is corrected, or no longer used because the user took it back. Its theme is corrected where it repeats the
    wrong value."""
    if o["action"] == "retract":
        done = {"status": "disputed"}
        reason = "status"
    else:
        found, reason = corrections.changes(old, o), "correction"
        day, precision = personal_repo.clean_date(found["date"])
        done = {"text": found["text"], "event_date": day, "precision": precision, "status": "confirmed"}
    version = personal_repo.amend(store, "observation", old["id"], done, reason, old["version"], commit_id)
    if version != old["version"]:
        record["corrected"].append({"type": "observation", "id": old["id"], "version": version, "how": o["action"]})
    item = personal_repo.item(store, old["item_id"]) if old["item_id"] and o["action"] == "correct" else None
    if item:
        fields = {k: corrections.title(item[k], o) for k in ("title", "text") if item[k]}
        after = personal_repo.amend(store, "item", item["id"], fields, "correction", item["version"], commit_id)
        if after != item["version"]:
            record["corrected"].append({"type": "item", "id": item["id"], "version": after, "how": "correct"})


def _new_item(store, o, contexts, source, record):
    item = personal_repo.insert_item(store, o["category"], o["title"], contexts, origin="model_inference")
    personal_repo.add_evidence(store, "item", item, source["session_id"], note=source["note"])
    record["items"].append(item)
    return item


def _add_feeling(store, e, commit_id, session_id, record):
    f = e["fields"]
    if mental_repo.exists_like(store, f["day"], f.get("words", ""), f["emotions"], f.get("time")):
        return
    record["feelings"].append(mental_repo.insert(store, e["source"], e["status"], session_id, commit_id, **f))


def _add_goals(store, goals, today, source, record):
    for g in goals:
        goal = goals_repo.get_goal(store, g["goal_id"])
        if goal is None or goal["status"] == "completed":
            record["skipped"].append(f"goal “{g['name']}” is no longer active")
            continue
        if g["note"]:
            nid = goals_repo._insert_note(store, goal["id"], "note", g["note"], today, "model_inference")
            store.execute("INSERT INTO evidence(record_id, session_id, turn_id, speaker, note) VALUES(?,?,?,?,?)",
                          (nid, source["session_id"], None, "reflection", source["note"]))
            record["notes"].append({"id": nid, "goal_id": goal["id"], "goal": goal["text"]})
        for mid in g["met"]:
            m = goals_repo.get_milestone(store, mid)
            if m and m["status"] == "open":
                goals_repo._set_milestone_status(store, mid, "met")
                record["milestones"].append({"id": mid, "goal": goal["text"], "title": m["title"]})


def _close(conn, session, draft, record):
    """Marks the session reviewed after the last turn it covered, appends the summary to any earlier one, closes chat
    suggestions nobody confirmed and stores the log and the record."""
    sid = session["id"]
    for row in proposals_mod.list_chat_proposals(conn, sid, ("pending", "in_review")):
        if row["kind"] not in proposals_mod.CARD_KINDS:
            record["unconfirmed"].append(row["kind"])
        conn.execute("UPDATE chat_proposals SET status = 'dismissed', decided_utc = ? WHERE id = ?",
                     (db.utc_now(), row["id"]))
    last = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM turns WHERE session_id = ?", (sid,)).fetchone()[0]
    combined = "\n\n".join(p for p in ((session["summary"] or "").strip(), (draft.summary or "").strip()) if p) or None
    conn.execute("UPDATE sessions SET state = 'reviewed', summary = ?, committed_seq = ? WHERE id = ?",
                 (combined, last, sid))
    conn.execute("INSERT INTO session_commits(id, session_id, revision, summary, record_json, created_utc) "
                 "VALUES(?,?,?,?,?,?)", (draft.commit_id, sid, session["revision"], (draft.summary or "").strip(),
                                         json.dumps(record), db.utc_now()))
    if draft.jobs:
        partial = draft.omitted_turns or any(s != "done" for s in draft.jobs.values())
        conn.execute("INSERT OR REPLACE INTO session_logs(id, session_id, revision, commit_id, first_seq, last_seq, "
                     "log_json, extractor, status, created_utc) VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (db.new_id(), sid, session["revision"], draft.commit_id, session["committed_seq"] + 1, last,
                      json.dumps(draft.log), "session-1", "partial" if partial else "complete", db.utc_now()))


def latest(conn, session_id):
    """The newest commit of a session, with its record decoded, or None."""
    row = conn.execute("SELECT * FROM session_commits WHERE session_id = ? ORDER BY created_utc DESC, rowid DESC "
                       "LIMIT 1", (session_id,)).fetchone()
    if row is None:
        return None
    return {**dict(row), "record": json.loads(row["record_json"])}


def details(store, session_conn, commit):
    """What a commit added, as it is now: {"sections": [{"name", "entries"}], "feelings", "notes", "log"}. Entries deleted
    since are simply not there."""
    rec, sections = commit["record"], {}
    for oid in rec.get("observations", []):
        o = personal_repo.observation(store, oid)
        if o and not o["context_ids"]:
            sections.setdefault("", {"id": "", "name": "Not filed yet", "entries": []})["entries"].append(o)
        for cid in o["context_ids"] if o else ():
            context = contexts_repo.get_context(store, cid)
            sections.setdefault(cid, {"id": cid, "name": context["name"], "entries": []})["entries"].append(o)
    for c in rec.get("contexts", []):                       # commits of earlier versions
        sections.setdefault(c["id"], {"id": c["id"], "name": c["name"], "entries": []})["entries"].append(
            {"text": c["text"], "status": "confirmed", "event_date": None, "stance": "support"})
    mended = []
    for c in rec.get("corrected", []):
        o = personal_repo.observation(store, c["id"]) if c["type"] == "observation" else None
        if o:
            mended.append({"how": c["how"], "text": o["text"], "event_date": o["event_date"],
                           "names": [contexts_repo.get_context(store, cid)["name"] for cid in o["context_ids"]]})
    notes = []
    for n in rec.get("notes", []):
        row = store.execute("SELECT note FROM progress WHERE id = ?", (n["id"],)).fetchone()
        notes += [{"goal": n["goal"], "text": row["note"]}] if row else []
    log = session_conn.execute("SELECT log_json FROM session_logs WHERE commit_id = ?", (commit["id"],)).fetchone()
    return {"sections": sorted(sections.values(), key=lambda s: s["name"].lower()), "notes": notes, "corrected": mended,
            "feelings": [e for e in (mental_repo.get(store, i) for i in rec.get("feelings", [])) if e],
            "log": json.loads(log["log_json"]) if log else {}}


def undo(store, session_conn, session_id):
    """Reverses the latest commit's changes. Whatever the user edited or confirmed since stays, and `kept` names its
    context. The session summary stays. Returns {"restored", "kept", "notes", "milestones", "entries", "feelings"}."""
    c = latest(session_conn, session_id)
    if c is None or c["undone_utc"]:
        raise ValueError("there is nothing to undo")
    rec = c["record"]
    out = {"restored": [], "kept": [], "notes": 0, "milestones": 0, "entries": 0, "feelings": 0}
    store.execute("BEGIN IMMEDIATE")
    try:
        out["kept"] += [f"the pattern “{t}”" for t in pattern_repo.undo(store, c["id"])]     # before the notes it rests on
        moved_back = reorganize.undo(store, c["id"])        # first, so that every note is where the rest expects it
        out["kept"] += moved_back
        for v in rec.get("overviews", []):
            store.execute("DELETE FROM section_views WHERE context_id = ? AND version = ? AND origin != 'user_entry'",
                          (v["context_id"], v["version"]))
        for rid in rec.get("relations", []):
            store.execute("DELETE FROM personal_relations WHERE id = ? AND status = 'tentative'", (rid,))
        for eid in rec.get("evidence", []):
            store.execute("DELETE FROM personal_evidence WHERE id = ?", (eid,))
        for oid in rec.get("observations", []):
            o = personal_repo.observation(store, oid)
            if o is None:
                continue
            gone = personal_repo.remove_unchanged(store, "observation", oid)
            out["entries"] += bool(gone)
            names = [contexts_repo.get_context(store, i)["name"] for i in o["context_ids"]] or ["Not filed yet"]
            out["restored" if gone else "kept"] += names
        for fix in reversed(rec.get("corrected", [])):
            done = personal_repo.undo_amend(store, fix["type"], fix["id"], fix["version"], c["id"])
            if fix["type"] == "observation" and done is not None:
                now = personal_repo.observation(store, fix["id"])
                names = [contexts_repo.get_context(store, i)["name"] for i in now["context_ids"]]
                out["restored" if done else "kept"] += names
        for iid in rec.get("items", []):
            personal_repo.remove_unchanged(store, "item", iid, rec.get("assigned", []))
        ledger.undo(store, c["id"])                         # what it had said about people, occasions and periods of notes that stay
        for eid in rec.get("feelings", []):
            gone = mental_repo.remove_unchanged(store, eid)
            out["feelings"] += bool(gone)
            if gone is False:
                out["kept"].append("Mental State")
        for ctx in rec["contexts"]:
            now = contexts_repo.get_context(store, ctx["id"])
            if now is None:
                continue
            if now["version"] != ctx["after_version"]:
                out["kept"].append(ctx["name"])
                continue
            contexts_repo._update_context(store, ctx["id"], body=ctx["before_body"],
                                          expected_version=ctx["after_version"])
            out["restored"].append(ctx["name"])
        for n in rec["notes"]:
            store.execute("DELETE FROM evidence WHERE record_id = ?", (n["id"],))
            out["notes"] += store.execute("DELETE FROM progress WHERE id = ?", (n["id"],)).rowcount
        for m in rec["milestones"]:
            row = goals_repo.get_milestone(store, m["id"])
            if row and row["status"] == "met":
                goals_repo._set_milestone_status(store, m["id"], "open")
                out["milestones"] += 1
        store.execute("COMMIT")
    except Exception:
        store.execute("ROLLBACK")
        raise
    out["kept"] = list(dict.fromkeys(out["kept"]))
    out["restored"] = [x for x in dict.fromkeys(out["restored"]) if x not in out["kept"]]
    with session_conn:
        session_conn.execute("UPDATE session_commits SET undone_utc = ? WHERE id = ?", (db.utc_now(), c["id"]))
        session_conn.execute("UPDATE session_logs SET status = 'undone' WHERE commit_id = ?", (c["id"],))
    return out
