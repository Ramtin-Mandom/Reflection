"""Storage of patterns: revisions with their cases and evidence, the user's decisions, prepared cards and the local lookup.

- A reviewed interpretation is a revision and never changes afterwards; a new view of it is the next one. Each revision holds its own
  cases, so "how it was counted then" stays true, and Undo is a step back to the one before.
- The user's words stay in the notes. A case points at a note and the version that was reviewed. Once the note has another version,
  the case is open again and counts as unknown until somebody looks at it (`app/pattern_sources.py`).
- A card is the approved text for a chat. Whatever it depends on withdraws it (the triggers in `app/db.py`), and `lookup` checks every
  dependency against what this chat may use before anything is ranked. No model is asked here.

Functions run inside the caller's transaction.
"""
import hashlib
import json
from dataclasses import dataclass

from app import clock, db, ledger, recall, tree_repo
from app import pattern_rules as rules
from app.pattern_sources import GONE
from app.personal_repo import Conflict, clean_date

TITLE_CHARS, CLAIM_CHARS, SHORT_CHARS = 80, 400, 200
NORMAL_CARDS, DEEP_CARDS = (2, 400), (4, 1000)          # how many, and how many tokens together
USABLE = ("supported", "active", "changing")
REVIEW_DAYS = (7, 730)
DECISIONS = {"agree": "agree", "partly": "partly", "disagree": "disagree", "reject": "rejected"}
SAME_CLAIM = 0.6


# ---------------------------------------------------------------- writing a revision

def _short(text, chars, what=""):
    text = " ".join((text or "").split())
    if what and not text:
        raise ValueError(f"{what} needs some text")
    if len(text) > chars:
        raise ValueError(f"{what or 'This'} can have at most {chars} characters")
    return text


def blank(title="", claim="", kind="behavior", contexts=(), **more):
    """An empty `spec`: one revision of a pattern as plain data."""
    return {"title": title, "kind": kind, "claim": claim, "unit": "", "rule": "", "start": None, "end": None, "aim": "", "origin": "user_entry",
            "contexts": [{"id": c, "relation": "include"} for c in contexts], "goals": [], "components": [], "cases": [], "tries": [],
            "cues": {"groups": [], "exclude": []}, **more}


def case(key, notes, occurred="unknown", impacts=(), **more):
    """One comparable occasion for a `spec`. `notes`: IDs of the notes that tell of it."""
    return {"key": key, "event": None, "entity": None, "label": "", "date": "", "eligible": "yes", "occurred": occurred, "status": "confirmed",
            "evidence": [{"id": n, "role": "support"} for n in notes], "impacts": list(impacts), "tries": [], **more}


def impact(dimension, direction, magnitude=None, outcome="", horizon="later", sources=(), **more):
    return {"dimension": dimension, "horizon": horizon, "outcome": outcome, "direction": direction, "magnitude": magnitude, "start": None, "end": None,
            "attribution": "reported", "confidence": "some", "assessment": "", "sources": list(sources), **more}


def create(conn, spec, lifecycle="candidate", verdict="none", commit_id=None, run_id=None, reason="", importance=None, wants=""):
    pid, now = db.new_id(), db.utc_now()
    conn.execute("INSERT INTO patterns(id, lifecycle, verdict, importance, wants, commit_id, created_utc, updated_utc) VALUES(?,?,?,?,?,?,?,?)",
                 (pid, lifecycle, verdict, importance, wants, commit_id, now, now))
    _write(conn, pid, 1, None, spec, reason, commit_id, run_id)
    return pid


def revise(conn, pid, spec, reason="", expected_rev=None, commit_id=None, run_id=None):
    """A new revision. The cards of the old one are withdrawn at once; the new wording needs the user's approval again."""
    p = _must(conn, pid)
    if expected_rev is not None and p["current_rev"] != expected_rev:
        raise Conflict("This pattern changed since you opened it")
    rev = conn.execute("SELECT MAX(rev) FROM pattern_revisions WHERE pattern_id = ?", (pid,)).fetchone()[0] + 1
    withdraw(conn, pid)
    _write(conn, pid, rev, p["current_rev"], spec, reason, commit_id, run_id)
    conn.execute("UPDATE patterns SET current_rev = ?, version = version + 1, updated_utc = ? WHERE id = ?", (rev, db.utc_now(), pid))
    return rev


def _write(conn, pid, rev, parent, spec, reason, commit_id, run_id):
    title, claim = _short(spec["title"], TITLE_CHARS, "The title"), _short(spec["claim"], CLAIM_CHARS, "The finding")
    conn.execute("INSERT INTO pattern_revisions(pattern_id, rev, parent_rev, title, kind, claim, unit, opportunity_rule, start_date, end_date, aim, "
                 "cues_json, origin, reason, run_id, commit_id, created_utc) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (pid, rev, parent, title, spec["kind"], claim, _short(spec["unit"], SHORT_CHARS), _short(spec["rule"], SHORT_CHARS), spec["start"],
                  spec["end"], _short(spec["aim"], SHORT_CHARS), json.dumps(rules.clean_cues(spec["cues"])), spec["origin"], reason[:SHORT_CHARS], run_id,
                  commit_id, db.utc_now()))
    conn.executemany("INSERT INTO pattern_contexts(pattern_id, rev, context_id, relation) SELECT ?, ?, id, ? FROM contexts WHERE id = ?",
                     [(pid, rev, c["relation"], c["id"]) for c in spec["contexts"]])
    conn.executemany("INSERT INTO pattern_goals(pattern_id, rev, goal_id, relation, level, goal_updated) SELECT ?, ?, id, ?, ?, updated_utc FROM goals "
                     "WHERE id = ?", [(pid, rev, g["relation"], g["level"], g["id"]) for g in spec["goals"]])
    everywhere = {}                                         # note ID -> its evidence rows, for what isn't about one case
    for c in spec["cases"]:
        cid, own = db.new_id(), {}
        day = clean_date(c["date"])[0] if c["date"] else None
        notes = [(e, _note(conn, e["id"])) for e in c["evidence"]]
        notes = [(e, n) for e, n in notes if n]
        if not notes:
            continue                                        # deleted meanwhile
        day = day or min((n["event_date"] for _, n in notes if n["event_date"]), default=None)
        conn.execute("INSERT INTO pattern_cases(id, pattern_id, rev, comparison_key, event_id, entity_id, label, event_date, eligible, occurred, status) "
                     "VALUES(?,?,?,?,?,(SELECT id FROM entities WHERE id = ?),?,?,?,?,?)",
                     (cid, pid, rev, c["key"], c["event"] or notes[0][1]["event"], c["entity"], _short(c["label"], SHORT_CHARS), day, c["eligible"], c["occurred"],
                      c["status"]))
        for e, n in notes:
            own[e["id"]] = _evidence(conn, pid, rev, cid, n, e.get("version") or n["version"], e.get("role", "support"))
            everywhere.setdefault(e["id"], own[e["id"]])
        made = {}
        for i in c["impacts"]:
            sources = [own[s] for s in i["sources"] if s in own]
            if not sources:
                if set(i["sources"]) <= own.keys():
                    raise ValueError("A consequence needs a note that tells of it")
                continue
            if i["dimension"] not in rules.DIMENSIONS and not i["dimension"].strip():
                raise ValueError("Say what the consequence is about")
            iid = made[(i["dimension"], i["horizon"])] = db.new_id()
            conn.execute("INSERT INTO pattern_impacts(id, case_id, dimension, horizon, outcome, direction, magnitude, start_date, end_date, attribution, "
                         "confidence, assessment) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                         (iid, cid, i["dimension"][:40], i["horizon"], _short(i["outcome"], 60), i["direction"], i["magnitude"], i.get("start"), i.get("end"),
                          i["attribution"], i["confidence"], i["assessment"]))
            conn.executemany("INSERT OR IGNORE INTO pattern_impact_sources VALUES(?,?)", [(iid, s) for s in sources])
        for t in c["tries"]:
            _try(conn, pid, rev, cid, t, own, made)
    for n, x in enumerate(spec["components"]):
        sources = [everywhere[s] for s in x["sources"] if s in everywhere]
        if x["sources"] and not sources:
            continue
        xid = db.new_id()
        conn.execute("INSERT INTO pattern_components(id, pattern_id, rev, kind, position, text, status) VALUES(?,?,?,?,?,?,?)",
                     (xid, pid, rev, x["kind"], n, _short(x["text"], SHORT_CHARS, "This step"), x["status"]))
        conn.executemany("INSERT OR IGNORE INTO pattern_component_sources VALUES(?,?)", [(xid, s) for s in sources])
    for t in spec["tries"]:
        _try(conn, pid, rev, None, t, everywhere, {})


def _try(conn, pid, rev, cid, t, evidence, impacts):
    tid = db.new_id()
    conn.execute("INSERT INTO pattern_interventions(id, pattern_id, rev, case_id, strategy, prediction, attempted, impact_id, interpretation) "
                 "VALUES(?,?,?,?,?,?,?,?,?)", (tid, pid, rev, cid, _short(t["strategy"], SHORT_CHARS, "The strategy"), _short(t.get("prediction"), SHORT_CHARS),
                                               t.get("attempted", "suggested"), impacts.get(tuple(t.get("outcome") or ())), _short(t.get("interpretation"), SHORT_CHARS)))
    conn.executemany("INSERT OR IGNORE INTO pattern_intervention_sources VALUES(?,?)", [(tid, evidence[s]) for s in t.get("sources", ()) if s in evidence])


def _note(conn, oid):
    return conn.execute(f"SELECT o.id, o.version, o.event_date, {ledger.event_sql()} AS event, m.version AS member FROM personal_observations o LEFT JOIN "
                        "event_members m ON m.observation_id = o.id WHERE o.id = ?", (oid,)).fetchone()


def _evidence(conn, pid, rev, cid, note, version, role):
    eid = db.new_id()
    conn.execute("INSERT INTO pattern_evidence(id, pattern_id, rev, case_id, observation_id, observation_version, event_id, member_version, role) "
                 "VALUES(?,?,?,?,?,?,?,?,?)", (eid, pid, rev, cid, note["id"], version, note["event"], note["member"], role))
    return eid


# ---------------------------------------------------------------- reading

def get(conn, pid):
    r = conn.execute("SELECT * FROM patterns WHERE id = ?", (pid,)).fetchone()
    return dict(r) if r else None


def _must(conn, pid):
    p = get(conn, pid)
    if p is None:
        raise Conflict("This pattern no longer exists")
    return p


def listed(conn):
    """Every pattern with the title and claim of its current revision, the last changed first."""
    return [dict(r) for r in conn.execute(
        "SELECT p.*, r.title, r.claim, r.kind FROM patterns p JOIN pattern_revisions r ON r.pattern_id = p.id AND r.rev = p.current_rev "
        "ORDER BY p.updated_utc DESC, p.id")]


def load(conn, pid, rev=None):
    """One revision as a `spec`. Each piece of evidence has `ok`: whether its note still is what was reviewed."""
    r = conn.execute("SELECT * FROM pattern_revisions WHERE pattern_id = ? AND rev = COALESCE(?, (SELECT current_rev FROM patterns WHERE id = ?))",
                     (pid, rev, pid)).fetchone()
    if r is None:
        return None
    at = (pid, r["rev"])
    q = lambda sql: conn.execute(sql, at).fetchall()  # noqa: E731
    notes, note_of = {}, {}
    for e in q("SELECT e.*, o.text, o.event_date, o.version AS now, o.status AS note_status, o.superseded_by, COALESCE(o.commit_id, o.id) AS told, "
               f"{ledger.event_sql()} AS event_now, (SELECT group_concat(context_id) FROM observation_contexts x WHERE x.observation_id = o.id) AS places "
               "FROM pattern_evidence e JOIN personal_observations o ON o.id = e.observation_id WHERE e.pattern_id = ? AND e.rev = ? ORDER BY e.rowid"):
        note_of[e["id"]] = e["observation_id"]
        notes.setdefault(e["case_id"], []).append({
            "id": e["observation_id"], "version": e["observation_version"], "role": e["role"], "text": e["text"], "date": e["event_date"] or "", "told": e["told"],
            "context_ids": (e["places"] or "").split(",") if e["places"] else [], "later": bool(e["superseded_by"]),
            "ok": e["now"] == e["observation_version"] and e["note_status"] in ledger.USABLE and e["status"] != "disputed" and e["event_now"] == e["event_id"]})
    sources = {}
    for table, column, owner in (("pattern_impact_sources", "impact_id", ""), ("pattern_component_sources", "component_id", ""),
                                 ("pattern_intervention_sources", "intervention_id", "")):
        for s in q(f"SELECT s.{column}, s.evidence_id FROM pattern_evidence e JOIN {table} s ON s.evidence_id = e.id WHERE e.pattern_id = ? AND e.rev = ?"):
            sources.setdefault(s[0], []).append(note_of[s[1]])
    impacts, tries, where = {}, {}, {}
    for i in q("SELECT i.* FROM pattern_cases c JOIN pattern_impacts i ON i.case_id = c.id WHERE c.pattern_id = ? AND c.rev = ? ORDER BY i.rowid"):
        where[i["id"]] = [i["dimension"], i["horizon"]]
        impacts.setdefault(i["case_id"], []).append({
            "dimension": i["dimension"], "horizon": i["horizon"], "outcome": i["outcome"], "direction": i["direction"], "magnitude": i["magnitude"], "start": i["start_date"],
            "end": i["end_date"], "attribution": i["attribution"], "confidence": i["confidence"], "assessment": i["assessment"], "sources": sources.get(i["id"], [])})
    for t in q("SELECT * FROM pattern_interventions WHERE pattern_id = ? AND rev = ? ORDER BY rowid"):
        tries.setdefault(t["case_id"], []).append({"strategy": t["strategy"], "prediction": t["prediction"], "attempted": t["attempted"], "outcome": where.get(t["impact_id"]),
                                                   "interpretation": t["interpretation"], "sources": sources.get(t["id"], [])})
    return {"title": r["title"], "kind": r["kind"], "claim": r["claim"], "unit": r["unit"], "rule": r["opportunity_rule"], "start": r["start_date"], "end": r["end_date"],
            "aim": r["aim"], "origin": r["origin"], "cues": json.loads(r["cues_json"]), "rev": r["rev"],
            "contexts": [{"id": c["context_id"], "relation": c["relation"]} for c in q("SELECT * FROM pattern_contexts WHERE pattern_id = ? AND rev = ? ORDER BY context_id")],
            "goals": [{"id": g["goal_id"], "relation": g["relation"], "level": g["level"]} for g in q("SELECT * FROM pattern_goals WHERE pattern_id = ? AND rev = ? ORDER BY goal_id")],
            "components": [{"kind": x["kind"], "text": x["text"], "status": x["status"], "sources": sources.get(x["id"], [])}
                           for x in q("SELECT * FROM pattern_components WHERE pattern_id = ? AND rev = ? ORDER BY position")],
            "cases": [{"key": c["comparison_key"], "event": c["event_id"], "entity": c["entity_id"], "label": c["label"], "date": c["event_date"] or "", "eligible": c["eligible"],
                       "occurred": c["occurred"], "status": c["status"], "evidence": notes.get(c["id"], []), "impacts": impacts.get(c["id"], []), "tries": tries.get(c["id"], [])}
                      for c in q("SELECT * FROM pattern_cases WHERE pattern_id = ? AND rev = ? ORDER BY COALESCE(event_date, ''), rowid")],
            "tries": tries.get(None, [])}


def hydrate(conn, spec):
    """Adds what `load` knows about each note to a finding that isn't stored yet, so that the same rules can count it."""
    for c in spec["cases"]:
        for e in c["evidence"]:
            r = conn.execute("SELECT o.*, COALESCE(o.commit_id, o.id) AS told FROM personal_observations o WHERE o.id = ?", (e["id"],)).fetchone()
            places = [x[0] for x in conn.execute("SELECT context_id FROM observation_contexts WHERE observation_id = ?", (e["id"],))]
            e.setdefault("version", r["version"] if r else 0)
            e.update(ok=bool(r) and r["version"] == e["version"] and r["status"] in ledger.USABLE, text=r["text"] if r else "", date=(r["event_date"] or "") if r else "",
                     told=r["told"] if r else "", context_ids=places, later=bool(r and r["superseded_by"]))
    return spec


def rechecked(spec, key, **changes):
    """The spec after the user looked at one case again: its notes count as they are now. For `revise`."""
    out = json.loads(json.dumps(spec))
    for c in out["cases"]:
        if c["key"] == key:
            c.update(changes)
            c["date"] = changes.get("date", min((e["date"] for e in c["evidence"] if e["date"]), default=""))
            for e in c["evidence"]:
                e.pop("version", None)
    return out


def history(conn, pid):
    """[{"rev", "claim", "reason", "created_utc"}] and the user's decisions, newest first."""
    revs = [dict(r) for r in conn.execute("SELECT rev, title, claim, reason, origin, created_utc FROM pattern_revisions WHERE pattern_id = ? ORDER BY rev DESC", (pid,))]
    return revs, [dict(r) for r in conn.execute("SELECT * FROM pattern_reviews WHERE pattern_id = ? ORDER BY created_utc DESC, rowid DESC", (pid,))]


# ---------------------------------------------------------------- the user's decisions

def set_state(conn, pid, expected_version=None, **changes):
    """Lifecycle, importance, wants, muted, snooze_until, review_days: each on its own, none implies another."""
    p = _must(conn, pid)
    if expected_version is not None and p["version"] != expected_version:
        raise Conflict("This pattern changed since you opened it")
    if set(changes) - {"lifecycle", "importance", "wants", "muted", "snooze_until", "review_days", "verdict", "use_chat", "card_sha"}:
        raise ValueError("unknown field")
    if "review_days" in changes and not REVIEW_DAYS[0] <= changes["review_days"] <= REVIEW_DAYS[1]:
        raise ValueError(f"Choose between {REVIEW_DAYS[0]} and {REVIEW_DAYS[1]} days")
    changes = {k: v for k, v in changes.items() if p[k] != v}
    if changes:
        conn.execute(f"UPDATE patterns SET {', '.join(f'{k} = ?' for k in changes)}, version = version + 1, updated_utc = ? WHERE id = ?",
                     (*changes.values(), db.utc_now(), pid))
    if changes.get("lifecycle", p["lifecycle"]) not in USABLE or changes.get("muted") or changes.get("snooze_until") or "review_days" in changes:
        withdraw(conn, pid)


def decide(conn, pid, decision, reason=""):
    """What the user thinks of the claim. Disagreeing or rejecting takes it out of every chat at once and keeps it from being found again."""
    p = _must(conn, pid)
    conn.execute("INSERT INTO pattern_reviews(id, pattern_id, rev, decision, reason, created_utc) VALUES(?,?,?,?,?,?)",
                 (db.new_id(), pid, p["current_rev"], decision, reason[:SHORT_CHARS], db.utc_now()))
    if decision in DECISIONS:
        off = decision in ("disagree", "reject")
        set_state(conn, pid, verdict=DECISIONS[decision], **({"use_chat": 0, "card_sha": ""} if off else {}))
        if off:
            withdraw(conn, pid)
            suppress(conn, load(conn, pid))
        elif p["lifecycle"] in ("candidate", "investigating", "supported"):
            found = rules.counts(load(conn, pid))
            set_state(conn, pid, lifecycle="active" if decision == "agree" and rules.enough(found) and not found["unresolved"] else "investigating")


def note_edit(conn, pid, what):
    """The user changed something about it, so an Undo of the review that added it leaves it alone."""
    conn.execute("INSERT INTO pattern_reviews(id, pattern_id, rev, decision, reason, created_utc) VALUES(?,?,?,'edited',?,?)",
                 (db.new_id(), pid, _must(conn, pid)["current_rev"], what, db.utc_now()))


def suppress(conn, spec):
    """Remembers a refused claim by marks of its words, not by its wording, so that nothing of it can be read here."""
    conn.execute("INSERT INTO pattern_suppressions(id, marks_json, keys_json, created_utc) VALUES(?,?,?,?)",
                 (db.new_id(), json.dumps(_marks(spec)), json.dumps(sorted(c["key"] for c in spec["cases"] if c["occurred"] == "yes")), db.utc_now()))


def _marks(spec):
    return sorted({hashlib.sha256(w.encode()).hexdigest()[:12] for w in recall._terms(f"{spec['title']} {spec['claim']}")})


def suppressed(conn, spec):
    own, keys = set(_marks(spec)), {c["key"] for c in spec["cases"] if c["occurred"] == "yes"}
    for r in conn.execute("SELECT marks_json, keys_json FROM pattern_suppressions"):
        marks, old = set(json.loads(r[0])), set(json.loads(r[1]))
        words = len(own & marks) / len(own | marks) if own | marks else 0
        if words >= SAME_CLAIM or words >= SAME_CLAIM / 2 and keys and len(keys & old) / len(keys | old) >= 0.8:
            return True
    return False


def allow_again(conn):
    """The user wants refused findings to be allowed to come up again."""
    return conn.execute("DELETE FROM pattern_suppressions").rowcount


def delete(conn, pid, never_again=False):
    """The pattern with everything derived from it, checkpoints included. The notes it rested on stay."""
    spec = load(conn, pid)
    if spec is None:
        return
    if never_again:
        suppress(conn, spec)
    conn.execute("UPDATE pattern_run_batches SET result_json = '', request_text = '', state = CASE state WHEN 'done' THEN 'stale' ELSE state END "
                 "WHERE instr(result_json, ?) > 0 OR instr(request_text, ?) > 0", (pid, spec["claim"]))
    conn.execute("DELETE FROM patterns WHERE id = ?", (pid,))


def split(conn, pid, parts):
    """`parts`: [{"title", "claim", "keys", "contexts"}]. Each becomes a pattern of its own with those cases; the old one is retired. No part
    inherits the permission for chats."""
    p, spec = _must(conn, pid), load(conn, pid)
    if len(parts) < 2 or any(not x["keys"] for x in parts):
        raise ValueError("Each part needs at least one occasion")
    out = []
    for x in parts:
        new = {**spec, "title": x["title"], "claim": x["claim"], "cases": [c for c in spec["cases"] if c["key"] in x["keys"]], "cues": {"groups": [], "exclude": []},
               "contexts": [{"id": i, "relation": "include"} for i in x["contexts"]] if x.get("contexts") else spec["contexts"]}
        out.append(create(conn, new, "investigating", importance=p["importance"], wants=p["wants"], reason="split"))
        _lineage(conn, pid, p["current_rev"], out[-1], 1, "split")
    set_state(conn, pid, lifecycle="retired", use_chat=0, card_sha="")
    return out


def merge(conn, keep, other):
    """Puts the cases of `other` into `keep`, one per occasion. Where the two disagree about an occasion it is open again. Returns the
    keys of those."""
    a, b, p, q = load(conn, keep), load(conn, other), _must(conn, keep), _must(conn, other)
    if keep == other:
        raise ValueError("Choose two different patterns")
    at, open_ = {c["key"]: c for c in a["cases"]}, []
    for c in b["cases"]:
        mine = at.get(c["key"])
        if mine is None:
            a["cases"].append(c)
            continue
        if {mine["occurred"], c["occurred"]} == {"yes", "no"}:
            mine.update(occurred="unknown", status="tentative")
            open_.append(c["key"])
        elif mine["occurred"] == "unknown":
            mine["occurred"] = c["occurred"]
        have = {e["id"] for e in mine["evidence"]}
        mine["evidence"] += [e for e in c["evidence"] if e["id"] not in have]
        known = {(i["dimension"], i["horizon"], i["outcome"]) for i in mine["impacts"]}
        mine["impacts"] += [i for i in c["impacts"] if (i["dimension"], i["horizon"], i["outcome"]) not in known]
    have = {c["id"] for c in a["contexts"]}
    a["contexts"] += [c for c in b["contexts"] if c["id"] not in have]
    a["components"] += [x for x in b["components"] if x["text"] not in {y["text"] for y in a["components"]}]
    rev = revise(conn, keep, a, "merge")
    set_state(conn, keep, use_chat=0, card_sha="", **({"verdict": "none", "lifecycle": "investigating"} if open_ or p["verdict"] != q["verdict"] else {}))
    _lineage(conn, other, q["current_rev"], keep, rev, "merge")
    set_state(conn, other, lifecycle="retired", use_chat=0, card_sha="")
    return open_


def _lineage(conn, a, a_rev, b, b_rev, operation, commit_id=None):
    conn.execute("INSERT OR IGNORE INTO pattern_lineage VALUES(?,?,?,?,?,?,?)", (a, a_rev, b, b_rev, operation, commit_id, db.utc_now()))


def lineage(conn, pid):
    return [dict(r) for r in conn.execute("SELECT l.*, a.title AS from_title, b.title AS to_title FROM pattern_lineage l JOIN pattern_revisions a ON a.pattern_id = "
                                          "l.from_pattern AND a.rev = (SELECT current_rev FROM patterns WHERE id = l.from_pattern) JOIN pattern_revisions b ON b.pattern_id = "
                                          "l.to_pattern AND b.rev = (SELECT current_rev FROM patterns WHERE id = l.to_pattern) WHERE from_pattern = ? OR to_pattern = ?", (pid, pid))]


def relate(conn, a, b, kind, scope="", note_ids=(), commit_id=None):
    """Suggests how two patterns have to do with each other. It is only shown; once declined it isn't suggested again. Returns its ID or None."""
    pa, pb = _must(conn, a), _must(conn, b)
    if a == b or conn.execute("SELECT 1 FROM pattern_relations WHERE (from_pattern = ? AND to_pattern = ? OR from_pattern = ? AND to_pattern = ?) AND kind = ?",
                              (a, b, b, a, kind)).fetchone():
        return None
    proof = [r[0] for i in note_ids for r in conn.execute("SELECT id FROM pattern_evidence WHERE observation_id = ? AND (pattern_id = ? AND rev = ? OR pattern_id = ? AND "
                                                          "rev = ?)", (i, a, pa["current_rev"], b, pb["current_rev"]))]
    if not proof:
        return None
    rid = db.new_id()
    conn.execute("INSERT INTO pattern_relations(id, from_pattern, from_rev, to_pattern, to_rev, kind, scope, commit_id, created_utc) VALUES(?,?,?,?,?,?,?,?,?)",
                 (rid, a, pa["current_rev"], b, pb["current_rev"], kind, scope[:SHORT_CHARS], commit_id, db.utc_now()))
    conn.executemany("INSERT INTO pattern_relation_sources VALUES(?,?)", [(rid, e) for e in proof])
    return rid


def relations(conn, pid):
    return [dict(r) for r in conn.execute("SELECT x.*, a.title AS from_title, b.title AS to_title FROM pattern_relations x JOIN patterns p ON p.id = x.from_pattern JOIN patterns q ON "
                                          "q.id = x.to_pattern JOIN pattern_revisions a ON a.pattern_id = p.id AND a.rev = p.current_rev JOIN pattern_revisions b ON b.pattern_id = q.id AND "
                                          "b.rev = q.current_rev WHERE x.from_pattern = ? OR x.to_pattern = ? ORDER BY x.created_utc", (pid, pid))]


def answer_relation(conn, relation_id, accept):
    conn.execute("UPDATE pattern_relations SET status = ? WHERE id = ?", ("active" if accept else "declined", relation_id))


# ---------------------------------------------------------------- cards

def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def withdraw(conn, pid):
    conn.execute("DELETE FROM pattern_cues WHERE card_id IN (SELECT id FROM pattern_cards WHERE pattern_id = ?)", (pid,))
    conn.execute("UPDATE pattern_cards SET status = 'stale', text = '', cues_json = '{}' WHERE pattern_id = ? AND status = 'active'", (pid,))


def publish(conn, pid, text=None, scope_id="", today=None):
    """Makes the approved text available to chats, in one step with everything it depends on. The user saw exactly this text. `scope_id`:
    a narrower card for one context, from the occasions told there. Returns the card's ID."""
    p, spec, today = _must(conn, pid), load(conn, pid), today or clock.today()
    if p["lifecycle"] not in USABLE or p["verdict"] not in ("agree", "partly") or p["muted"]:
        raise ValueError("Only a pattern you agreed with can be used in a chat.")
    if GONE in (spec["title"], spec["claim"]) or rules.counts(spec, scope_id)["unresolved"]:
        raise ValueError("Something this pattern rests on changed. Look at those occasions first.")
    if rules.standing(spec, p["review_days"], today, scope_id) == "unknown":
        raise ValueError("Nothing recent tells whether this still holds, so it can't be used in a chat now.")
    text = " ".join((text or rules.card_text(spec, scope_id)).split())
    if wrong := rules.fits_facts(text, spec, scope_id):
        raise ValueError(wrong)
    generation = conn.execute("SELECT COALESCE(MAX(generation), 0) + 1 FROM pattern_cards WHERE pattern_id = ?", (pid,)).fetchone()[0]
    if scope_id:
        conn.execute("UPDATE pattern_cards SET status = 'stale', text = '' WHERE pattern_id = ? AND scope_id = ?", (pid, scope_id))
        conn.execute("DELETE FROM pattern_cues WHERE card_id IN (SELECT id FROM pattern_cards WHERE pattern_id = ? AND scope_id = ?)", (pid, scope_id))
    else:
        withdraw(conn, pid)
    shot, cid, cues = snapshot(conn, pid, today, scope_id, spec), db.new_id(), rules.clean_cues(spec["cues"])
    conn.execute("INSERT INTO pattern_cards(id, pattern_id, rev, scope_id, generation, text, tokens, groups, cues_json, valid_until, snapshot_id, created_utc) "
                 "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (cid, pid, spec["rev"], scope_id, generation, text, recall.tokens(text), len(cues["groups"]), json.dumps(cues),
                                                     rules.valid_until(spec, p["review_days"], scope_id), shot, db.utc_now()))
    contexts = [scope_id] if scope_id else [c["id"] for c in spec["contexts"] if c["relation"] == "include"]
    rows = {(c, "match", w, cid, n) for c in contexts for n, group in enumerate(cues["groups"]) for x in group for w in rules.cue_words(x)}
    title = recall._terms(spec["title"])
    rows |= {(c, "name", w, cid, len(title)) for c in contexts for w in title}
    conn.executemany("INSERT INTO pattern_cues VALUES(?,?,?,?,?)", sorted(rows))
    told = [c for c in spec["cases"] if not scope_id or any(scope_id in e["context_ids"] for e in c["evidence"])]
    needs = {("observation", e["id"]): e["version"] for c in told for e in c["evidence"]}
    needs.update({("goal", g["id"]): None for g in spec["goals"]})
    tree = tree_repo.nodes(conn)
    for c in {*contexts, *(x for case_ in told for e in case_["evidence"] for x in e["context_ids"])}:
        while c in tree:
            needs[("context", c)] = None
            c = tree[c].parent
    conn.executemany("INSERT INTO pattern_dependencies VALUES(?,?,?,?,?)", [(cid, kind, i, version, generation) for (kind, i), version in needs.items()])
    set_state(conn, pid, use_chat=1, **({"card_sha": _sha(text)} if not scope_id else {}))
    return cid


def stop_in_chats(conn, pid):
    withdraw(conn, pid)
    set_state(conn, pid, use_chat=0, card_sha="")


def card(conn, pid, scope_id=""):
    r = conn.execute("SELECT * FROM pattern_cards WHERE pattern_id = ? AND scope_id = ? AND status = 'active'", (pid, scope_id)).fetchone()
    return dict(r) if r else None


def restore_card(conn, pid, today=None):
    """After an audit: a withdrawn card comes back only when the facts give, word for word, the text the user approved."""
    p = get(conn, pid)
    if not p or not p["use_chat"] or not p["card_sha"] or card(conn, pid):
        return False
    try:
        if _sha(" ".join(rules.card_text(load(conn, pid)).split())) != p["card_sha"]:
            return False
        publish(conn, pid, today=today)
        return True
    except ValueError:
        return False


def snapshot(conn, pid, today, scope_id="", spec=None):
    """Keeps how it was counted now, as numbers only. Returns the ID of the snapshot; an unchanged one isn't written twice."""
    p, spec = _must(conn, pid), spec or load(conn, pid)
    found = rules.counts(spec, scope_id)
    data = {k: found[k] for k in ("opportunities", "occurred", "not_occurred", "unknown", "unresolved", "sessions")}
    data["outcomes"] = [{"dimension": d, "horizon": h, **{k: o[k] for k in ("of", "reported", "missing", "helpful", "harmful", "negligible", "helpful_sizes", "harmful_sizes")}}
                        for (d, h), o in found["outcomes"].items()]
    active = {r[0] for r in conn.execute("SELECT id FROM goals WHERE status = 'active'")}
    data.update(trend=rules.trend(spec, scope_id), standing=rules.standing(spec, p["review_days"], today, scope_id),
                change=rules.score(rules.inputs(spec, p, "harmful", today, scope_id, active)), reinforce=rules.score(rules.inputs(spec, p, "helpful", today, scope_id, active)))
    text = json.dumps(data, sort_keys=True)
    last = conn.execute("SELECT id, rev, data_json FROM pattern_snapshots WHERE pattern_id = ? AND scope_id = ? ORDER BY created_utc DESC, rowid DESC LIMIT 1", (pid, scope_id)).fetchone()
    if last and last["rev"] == spec["rev"] and last["data_json"] == text:
        return last["id"]
    sid, days = db.new_id(), [c["date"] for c in rules.comparable(spec, scope_id) if c["date"]]
    conn.execute("INSERT INTO pattern_snapshots(id, pattern_id, rev, scope_id, window_start, window_end, data_json, policy, created_utc) VALUES(?,?,?,?,?,?,?,?,?)",
                 (sid, pid, spec["rev"], scope_id, min(days, default=None), max(days, default=None), text, rules.POLICY, db.utc_now()))
    return sid


def snapshots(conn, pid, scope_id=""):
    """Oldest first, with their numbers decoded."""
    return [{**dict(r), "data": json.loads(r["data_json"])} for r in conn.execute(
        "SELECT * FROM pattern_snapshots WHERE pattern_id = ? AND scope_id = ? ORDER BY created_utc, rowid", (pid, scope_id))]


# ---------------------------------------------------------------- finding the card that fits a message

@dataclass(frozen=True)
class Card:
    id: str
    pattern_id: str
    title: str
    text: str
    ref: str                    # "pattern:<id>@<revision>.<generation>/<scope>": part of the consent and of what was delivered
    tokens: int
    named: bool = False         # the user asked for this very pattern


def lookup(conn, message, context_ids, elig, delivered=(), off=(), room=NORMAL_CARDS[1], limits=NORMAL_CARDS, today=None):
    """The approved cards for one message, best first. `context_ids`: the sections it matched; `elig`: what it may use at all (`app/eligible.py`).
    One card, unless the user asks for several by name."""
    today, named = (today or clock.today()).isoformat(), set()
    words = rules.said_words(message)
    if rules._ASKS_FOR_IT.search(message or ""):
        named = _hits(conn, "name", sorted(recall._terms(message)), elig.allowed)
    matched = _hits(conn, "match", words, context_ids)
    found = matched | named
    if not found:
        return []
    rows = []
    for r in _in(conn, "SELECT c.*, p.importance, p.use_chat, p.verdict, p.lifecycle, p.muted, p.snooze_until, p.current_rev, r.title FROM pattern_cards c JOIN patterns p ON "
                 "p.id = c.pattern_id JOIN pattern_revisions r ON r.pattern_id = c.pattern_id AND r.rev = c.rev WHERE c.status = 'active' AND c.id IN", list(found)):
        by_name = r["id"] in named and rules.asks_by_name(message, r["title"])
        if not _live(r, today) or r["pattern_id"] in off:
            continue
        hits = 100 if by_name else rules.fits(message, json.loads(r["cues_json"])) if r["id"] in matched else 0
        if hits:
            rows.append((r, hits, by_name))
    permitted = _permitted(conn, [r["id"] for r, *_ in rows], elig)
    rows = [x for x in rows if x[0]["id"] in permitted]                     # before anything is ranked
    rows.sort(key=lambda x: (not x[2], -x[1], bool(x[0]["scope_id"]), -(x[0]["importance"] or 0), x[0]["valid_until"] < today, x[0]["pattern_id"]))
    out, left, seen = [], min(room, limits[1]), set()
    for r, _, by_name in rows:
        ref = f"pattern:{r['pattern_id']}@{r['rev']}.{r['generation']}" + (f"/{r['scope_id']}" if r["scope_id"] else "")
        if r["pattern_id"] in seen or ref in delivered or r["tokens"] > left or len(out) >= (limits[0] if by_name else 1):
            continue
        seen.add(r["pattern_id"])
        left -= r["tokens"]
        out.append(Card(r["id"], r["pattern_id"], r["title"], r["text"], ref, r["tokens"], by_name))
    return out


def _live(r, today):
    return r["use_chat"] and r["verdict"] in ("agree", "partly") and r["lifecycle"] in USABLE and not r["muted"] and r["current_rev"] == r["rev"] \
        and not (r["snooze_until"] and r["snooze_until"] > today) and bool(r["valid_until"]) and r["valid_until"] >= today


def _in(conn, sql, ids, before=(), tail=""):
    for n in range(0, len(ids), 500):
        part = ids[n:n + 500]
        yield from conn.execute(f"{sql} ({','.join('?' * len(part))}) {tail}", (*before, *part))


def _hits(conn, kind, cues, context_ids):
    """The cards with a word of the message in every group ("match") or with all the words of their title ("name"; `part` is how many those are)."""
    if not cues or not context_ids:
        return set()
    marks, places = ",".join("?" * len(cues)), ",".join("?" * len(context_ids))
    every = "COUNT(DISTINCT q.part) >= (SELECT c.groups FROM pattern_cards c WHERE c.id = q.card_id)" if kind == "match" else "COUNT(DISTINCT q.cue) >= MAX(q.part)"
    return {r[0] for r in conn.execute(f"SELECT q.card_id FROM pattern_cues q WHERE q.context_id IN ({places}) AND q.kind = ? AND q.cue IN ({marks}) "
                                       f"GROUP BY q.card_id HAVING {every}", (*context_ids, kind, *cues))}


def _permitted(conn, card_ids, elig):
    """The cards of which every source may be used in this chat and still is what was approved."""
    bad, allowed = set(), set(elig.allowed)
    for d in _in(conn, "SELECT d.card_id, d.source_id, d.source_version, o.version, o.status, o.superseded_by, (SELECT group_concat(x.context_id) FROM observation_contexts x WHERE "
                 "x.observation_id = o.id) AS places FROM pattern_dependencies d LEFT JOIN personal_observations o ON o.id = d.source_id WHERE d.source_kind = 'observation' AND "
                 "d.card_id IN", list(card_ids)):
        if d["version"] != d["source_version"] or d["status"] not in ledger.USABLE or d["source_id"] in elig.notes or d["superseded_by"] in elig.notes \
                or not allowed & set((d["places"] or "").split(",")):
            bad.add(d["card_id"])
    for d in _in(conn, "SELECT card_id, source_id FROM pattern_dependencies WHERE source_kind = 'context' AND card_id IN", list(card_ids)):
        if d["source_id"] not in elig.tree or d["source_id"] in elig.blocked:
            bad.add(d["card_id"])
    return set(card_ids) - bad


def still_valid(conn, card_ids, elig, today=None):
    """Right before a request leaves: whether each of these cards could be chosen again."""
    today, ids = (today or clock.today()).isoformat(), list(card_ids)
    live = [r["id"] for r in _in(conn, "SELECT c.*, p.use_chat, p.verdict, p.lifecycle, p.muted, p.snooze_until, p.current_rev FROM pattern_cards c JOIN patterns p ON p.id = "
                                 "c.pattern_id WHERE c.status = 'active' AND c.id IN", ids) if _live(r, today)]
    return set(ids) == _permitted(conn, live, elig)


# ---------------------------------------------------------------- the local audit

def audit(conn, patterns, today):
    """Checks patterns without a model and repairs what is only derived. Returns [{"id", "spec", "state", "why", "suggest", "split"}]; `state`:
    unchanged, changed (its numbers), unresolved or blocked (withdrawn from chats)."""
    out = []
    conn.execute("DELETE FROM pattern_cues WHERE card_id IN (SELECT id FROM pattern_cards WHERE status != 'active')")
    for p in patterns:
        spec = load(conn, p["id"])
        found = rules.counts(spec)
        last = conn.execute("SELECT id FROM pattern_snapshots WHERE pattern_id = ? AND scope_id = '' ORDER BY created_utc DESC, rowid DESC LIMIT 1", (p["id"],)).fetchone()
        now = snapshot(conn, p["id"], today, "", spec)
        restore_card(conn, p["id"], today)
        state, why = "unchanged", ""
        if found["unresolved"]:
            state, why = "unresolved", "An occasion changed or isn't settled yet."
        elif p["use_chat"] and not card(conn, p["id"]):
            state, why = "blocked", "Its text for chats needs your approval again."
        elif rules.standing(spec, p["review_days"], today) == "unknown" and p["lifecycle"] in USABLE:
            state, why = "unresolved", "Nothing recent tells whether it still holds."
        elif last is None or last["id"] != now:
            state, why = "changed", "Its numbers are up to date again."
        out.append({"id": p["id"], "spec": spec, "state": state, "why": why, "suggest": rules.suggestion(spec, p), "split": rules.opposite(spec)})
    return out


def usable_events(conn, elig, since=""):
    """The occasions a review may read, oldest first: [{"key", "date", "contexts", "notes": [{"id", "version", "text", "date", "told"}]}]. Only what the user
    reported, only from allowed sections, and nothing that also belongs to a closed one."""
    if not elig.allowed:
        return []
    out = {}
    for r in _in(conn, f"SELECT DISTINCT o.id, o.version, o.text, o.event_date, o.recorded_utc, COALESCE(o.commit_id, o.id) AS told, {ledger.event_sql()} AS event, (SELECT "
                 "group_concat(x.context_id) FROM observation_contexts x WHERE x.observation_id = o.id) AS places FROM personal_observations o JOIN observation_contexts c ON "
                 "c.observation_id = o.id WHERE o.status IN ('confirmed', 'tentative') AND o.origin != 'model_inference' AND o.speaker = 'user' AND c.context_id IN", list(elig.allowed)):
        if r["id"] in elig.notes:
            continue
        e = out.setdefault(r["event"], {"key": r["event"], "date": "", "recorded": "", "contexts": set(), "notes": {}})
        e["notes"][r["id"]] = {"id": r["id"], "version": r["version"], "text": r["text"], "date": r["event_date"] or "", "told": r["told"]}
        e["contexts"] |= set((r["places"] or "").split(",")) & set(elig.allowed)
        e["recorded"] = max(e["recorded"], r["recorded_utc"])
        e["date"] = min(x for x in (e["date"], r["event_date"]) if x) if e["date"] or r["event_date"] else ""
    rows = [{**e, "notes": list(e["notes"].values())} for e in out.values() if not since or not e["date"] or e["date"] >= since[:len(e["date"])]]
    return sorted(rows, key=lambda e: (e["date"] or e["recorded"][:10], e["key"]))


# ---------------------------------------------------------------- Undo and export

def undo(conn, commit_id):
    """Takes back what a review after this End session commit added. Returns the titles of the patterns that stay because the user changed them since."""
    kept = []
    conn.execute("UPDATE pattern_run_batches SET result_json = '', state = 'stale' WHERE run_id IN (SELECT id FROM pattern_runs WHERE commit_id = ?)", (commit_id,))
    conn.execute("UPDATE pattern_runs SET state = 'cancelled', updated_utc = ? WHERE commit_id = ?", (db.utc_now(), commit_id))
    conn.execute("DELETE FROM pattern_relations WHERE commit_id = ?", (commit_id,))
    for r in conn.execute("SELECT r.*, p.current_rev, p.commit_id AS made_by FROM pattern_revisions r JOIN patterns p ON p.id = r.pattern_id WHERE r.commit_id = ? ORDER BY r.rev DESC",
                          (commit_id,)).fetchall():
        pid, rev = r["pattern_id"], r["rev"]
        since = conn.execute("SELECT 1 FROM pattern_reviews WHERE pattern_id = ? AND rev = ? AND decision != 'accepted'", (pid, rev)).fetchone()
        parent = conn.execute("SELECT 1 FROM pattern_revisions WHERE pattern_id = ? AND rev = ?", (pid, r["parent_rev"])).fetchone()
        if r["current_rev"] != rev or since or r["parent_rev"] and not parent:
            kept.append(r["title"])
            continue
        withdraw(conn, pid)
        if r["parent_rev"] is None:
            conn.execute("DELETE FROM patterns WHERE id = ?", (pid,))
            continue
        conn.execute("UPDATE patterns SET current_rev = ?, version = version + 1, updated_utc = ? WHERE id = ?", (r["parent_rev"], db.utc_now(), pid))
        conn.execute("DELETE FROM pattern_revisions WHERE pattern_id = ? AND rev = ?", (pid, rev))
        conn.execute("DELETE FROM pattern_snapshots WHERE pattern_id = ? AND rev = ?", (pid, rev))
        conn.execute("DELETE FROM pattern_cards WHERE pattern_id = ? AND rev = ?", (pid, rev))
    return kept


def collect(conn):
    """For the export: the current revision of every pattern, with the notes it rests on by ID."""
    out = []
    for p in listed(conn):
        s = load(conn, p["id"])
        out.append({"id": p["id"], **{k: p[k] for k in ("lifecycle", "verdict", "importance", "wants", "use_chat", "created_utc", "updated_utc")},
                    **{k: s[k] for k in ("title", "kind", "claim", "unit", "aim", "contexts", "goals", "components", "tries")},
                    "cases": [{**{k: c[k] for k in ("date", "label", "occurred", "status", "impacts", "tries")}, "notes": [e["id"] for e in c["evidence"]]} for c in s["cases"]]})
    return out
