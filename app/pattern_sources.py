"""What happens to patterns when a note they rest on changes or goes. Called by `app/ledger.py` inside the caller's transaction, so
nobody ever sees a pattern that still counts, or still words, what isn't there any more. The prepared cards are withdrawn by the
database itself (the triggers in `app/db.py`)."""
import json
import re

from app import db

GONE = "(removed together with the note it came from)"
RUN = 4             # this many words in a row that a deleted note also had count as its wording


def changed(conn, observation_id, version, same_as=None):
    """A corrected, moved or withdrawn note no longer supports what was reviewed: its evidence keeps the version it was reviewed
    in, so it stops counting (`app/pattern_rules.py`). `same_as`: an undo brought back exactly that version."""
    if same_as is not None:
        conn.execute("UPDATE pattern_evidence SET observation_version = ? WHERE observation_id = ? AND observation_version = ?",
                     (version, observation_id, same_as))


def _runs(text):
    words = re.findall(r"\w+", (text or "").lower())
    return {tuple(words[i:i + RUN]) for i in range(len(words) - RUN + 1)}


def gone(conn, observation_id):
    """Right before a note is deleted. Its cases, consequences and steps go with it unless another note says them too, revisions that
    used it are removed, and wording taken from it is cleared from what stays."""
    used = [r[0] for r in conn.execute("SELECT DISTINCT pattern_id FROM pattern_evidence WHERE observation_id = ?", (observation_id,))]
    if not used:
        return
    told = [conn.execute("SELECT text FROM personal_observations WHERE id = ?", (observation_id,)).fetchone()[0]]
    for r in conn.execute("SELECT old_json, new_json FROM personal_revisions WHERE record_id = ?", (observation_id,)):
        told += [v["text"] for v in map(json.loads, r) if v.get("text")]
    words = set().union(*map(_runs, told))
    whole = {" ".join(re.findall(r"\w+", t.lower())) for t in told}

    def repeats(text):
        plain = " ".join(re.findall(r"\w+", (text or "").lower()))
        return bool(words & _runs(text)) or bool(plain) and plain in whole
    for pid in used:
        rev = conn.execute("SELECT current_rev FROM patterns WHERE id = ?", (pid,)).fetchone()[0]
        conn.execute("DELETE FROM pattern_revisions WHERE pattern_id = ? AND rev != ? AND rev IN (SELECT rev FROM pattern_evidence WHERE "
                     "pattern_id = ? AND observation_id = ?)", (pid, rev, pid, observation_id))
        hit = [r[0] for r in conn.execute("SELECT id FROM pattern_evidence WHERE pattern_id = ? AND observation_id = ?", (pid, observation_id))]
        for table, key, join, column in (("pattern_impacts", "id", "pattern_impact_sources", "impact_id"),
                                         ("pattern_components", "id", "pattern_component_sources", "component_id"),
                                         ("pattern_interventions", "id", "pattern_intervention_sources", "intervention_id"),
                                         ("pattern_relations", "id", "pattern_relation_sources", "relation_id")):
            for e in hit:
                for r in conn.execute(f"SELECT {column} FROM {join} WHERE evidence_id = ?", (e,)).fetchall():
                    if not conn.execute(f"SELECT 1 FROM {join} WHERE {column} = ? AND evidence_id != ?", (r[0], e)).fetchone():
                        conn.execute(f"DELETE FROM {table} WHERE {key} = ?", (r[0],))
        conn.execute("DELETE FROM pattern_evidence WHERE pattern_id = ? AND observation_id = ?", (pid, observation_id))
        conn.execute("DELETE FROM pattern_cases WHERE pattern_id = ? AND id NOT IN (SELECT case_id FROM pattern_evidence WHERE case_id IS NOT NULL)", (pid,))
        _clear(conn, pid, repeats)
        if not conn.execute("SELECT 1 FROM pattern_evidence WHERE pattern_id = ?", (pid,)).fetchone():
            conn.execute("DELETE FROM patterns WHERE id = ?", (pid,))       # nothing is left that bears it out
            continue
        conn.execute("UPDATE patterns SET lifecycle = CASE WHEN lifecycle IN ('supported', 'active', 'changing') THEN 'investigating' ELSE "
                     "lifecycle END, card_sha = '', version = version + 1, updated_utc = ? WHERE id = ?", (db.utc_now(), pid))


def _clear(conn, pid, repeats):
    for table, columns in (("pattern_revisions", ("title", "claim", "unit", "opportunity_rule", "aim", "reason")), ("pattern_components", ("text",)),
                           ("pattern_cases", ("label",)), ("pattern_interventions", ("strategy", "prediction", "interpretation")),
                           ("pattern_reviews", ("reason",))):
        for column in columns:
            for r in conn.execute(f"SELECT rowid, {column} FROM {table} WHERE pattern_id = ?", (pid,)).fetchall():
                if repeats(r[1]):
                    conn.execute(f"UPDATE {table} SET {column} = ? WHERE rowid = ?", (GONE if column in ("title", "claim", "text") else "", r[0]))
    for r in conn.execute("SELECT i.rowid, i.outcome FROM pattern_impacts i JOIN pattern_cases c ON c.id = i.case_id WHERE c.pattern_id = ?", (pid,)).fetchall():
        if repeats(r[1]):
            conn.execute("UPDATE OR REPLACE pattern_impacts SET outcome = '(removed)' WHERE rowid = ?", (r[0],))
    for r in conn.execute("SELECT rowid, cues_json FROM pattern_revisions WHERE pattern_id = ?", (pid,)).fetchall():
        cues = json.loads(r[1])
        kept = {"groups": [[p for p in g if not repeats(p)] for g in cues.get("groups", [])], "exclude": [p for p in cues.get("exclude", []) if not repeats(p)]}
        if kept != {"groups": cues.get("groups", []), "exclude": cues.get("exclude", [])}:
            conn.execute("UPDATE pattern_revisions SET cues_json = ? WHERE rowid = ?", (json.dumps({**kept, "groups": [g for g in kept["groups"] if g]}), r[0]))
