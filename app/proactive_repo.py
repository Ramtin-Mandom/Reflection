"""Desktop follow-ups. Current goal and milestone state is read from its owner."""

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS proactive_followups(
        id TEXT PRIMARY KEY,
        scope TEXT NOT NULL,
        question TEXT NOT NULL,
        due_day TEXT NOT NULL,
        planned_day TEXT NOT NULL,
        topic TEXT NOT NULL,
        milestone_id TEXT NOT NULL DEFAULT '',
        goal_id TEXT NOT NULL DEFAULT '',
        origin TEXT NOT NULL CHECK(origin IN ('requested', 'automatic')),
        state TEXT NOT NULL DEFAULT 'open' CHECK(state IN ('open', 'resolved', 'dismissed')),
        changed_utc TEXT NOT NULL,
        revision INTEGER NOT NULL DEFAULT 1,
        evidence_id TEXT NOT NULL DEFAULT ''
    )""",
    """CREATE INDEX IF NOT EXISTS proactive_due
       ON proactive_followups(scope, state, due_day, id)""",
    """CREATE UNIQUE INDEX IF NOT EXISTS proactive_occurrence
       ON proactive_followups(scope, milestone_id, planned_day)
       WHERE milestone_id <> '' AND origin = 'automatic'""",
    """CREATE TABLE IF NOT EXISTS proactive_exclusions(topic TEXT PRIMARY KEY)""",
    """CREATE TABLE IF NOT EXISTS proactive_topics(goal_id TEXT PRIMARY KEY, review_day TEXT)""",
    """CREATE TABLE IF NOT EXISTS proactive_attention(
        id TEXT PRIMARY KEY,
        followup_id TEXT NOT NULL,
        session_id TEXT NOT NULL,
        local_day TEXT NOT NULL,
        shown_utc TEXT NOT NULL
    )""",
    """CREATE INDEX IF NOT EXISTS proactive_attention_day ON proactive_attention(local_day)""",
    """CREATE TABLE IF NOT EXISTS proactive_feedback(
        rating TEXT PRIMARY KEY,
        total INTEGER NOT NULL
    )""",
)

# Resolve against live owner facts at read time. This also handles Undo and edits
# from other clients without processing the same event twice.
_ROWS = """
SELECT f.*, g.text AS goal, g.target_date, g.status AS goal_status,
       m.title AS milestone, m.criteria, m.status AS milestone_status,
       COALESCE(m.updated_utc, g.updated_utc, '') AS owner_revision,
       m.met_utc, p.id AS approved_evidence, p.kind AS evidence_kind,
       CASE WHEN f.state <> 'open' THEN f.changed_utc
            ELSE COALESCE(p.created_utc, m.met_utc, g.completed_utc, f.changed_utc) END AS outcome_utc,
       CASE WHEN x.topic IS NOT NULL THEN 'excluded'
            WHEN f.goal_id <> '' AND g.id IS NULL THEN 'withdrawn'
            WHEN f.milestone_id <> '' AND m.id IS NULL THEN 'withdrawn'
            WHEN f.origin = 'automatic' AND COALESCE(t.review_day, g.target_date) IS NOT f.planned_day THEN 'withdrawn'
            WHEN f.origin = 'automatic' AND t.goal_id IS NULL THEN 'excluded'
            WHEN f.state <> 'open' THEN f.state
            WHEN m.status = 'met' OR p.id IS NOT NULL
                 OR (f.origin = 'automatic' AND g.status = 'completed') THEN 'resolved'
            WHEN g.status IS NOT NULL AND g.status <> 'active' THEN 'paused'
            ELSE 'open' END AS status
FROM proactive_followups f
LEFT JOIN milestones m ON m.id = f.milestone_id AND m.goal_id = f.goal_id
LEFT JOIN goals g ON g.id = f.goal_id
LEFT JOIN progress p ON p.id = f.evidence_id AND p.goal_id = f.goal_id AND p.origin <> 'model_inference'
LEFT JOIN proactive_exclusions x ON x.topic = f.topic
LEFT JOIN proactive_topics t ON t.goal_id = f.goal_id
"""


def get(conn, scope, identity):
    row = conn.execute(_ROWS + " WHERE f.id = ? AND f.scope = ?", (identity, scope)).fetchone()
    return dict(row) if row else None


def list_view(conn, scope, view, day, cutoff, end=None):
    filters = {
        "Today": ("status = 'open' AND due_day <= ?", (day,), "due_day, id"),
        "Upcoming": ("status = 'open' AND due_day > ?", (day,), "due_day, id"),
        "Recently resolved": ("status IN ('resolved', 'dismissed') AND outcome_utc >= ?",
                              (cutoff,), "outcome_utc DESC, id"),
        "Weekly review": ("status NOT IN ('withdrawn', 'excluded') AND planned_day BETWEEN ? AND ?",
                          (day, end), "planned_day, id"),
    }
    condition, args, order = filters[view]
    return [dict(row) for row in conn.execute(
        f"SELECT * FROM ({_ROWS} WHERE f.scope = ?) WHERE {condition} ORDER BY {order}", (scope, *args))]


def due_automatic(conn, day, oldest, revisit_before, max_shows, goal_id=""):
    return [dict(row) for row in conn.execute(
        f"""SELECT * FROM ({_ROWS} WHERE f.scope = '' AND f.origin = 'automatic'
            AND f.state = 'open' AND f.due_day BETWEEN ? AND ?
            AND (? = '' OR f.goal_id = ?)) AS candidate
            WHERE status = 'open'
              AND (SELECT COUNT(*) FROM proactive_attention d WHERE d.followup_id = candidate.id) < ?
              AND NOT EXISTS (SELECT 1 FROM proactive_attention d
                              WHERE d.followup_id = candidate.id AND d.shown_utc >= ?)
            ORDER BY due_day, id LIMIT 20""", (oldest, day, goal_id, goal_id, max_shows, revisit_before))]


def compact(conn, cutoff):
    """Prune only old, open derivations and their expired display history."""
    ids = [r[0] for r in conn.execute(
        """SELECT id FROM proactive_followups WHERE origin = 'automatic'
           AND state = 'open' AND planned_day < ? AND due_day < ? AND evidence_id = ''
           AND NOT EXISTS (SELECT 1 FROM goals g WHERE g.id = proactive_followups.goal_id
                           AND g.completed_utc >= ?)
           ORDER BY planned_day, id LIMIT 50""", (cutoff, cutoff, cutoff))]
    conn.executemany("DELETE FROM proactive_attention WHERE followup_id = ?", [(i,) for i in ids])
    conn.executemany("DELETE FROM proactive_followups WHERE id = ?", [(i,) for i in ids])


def requested_startup(conn, day):
    row = conn.execute(
        f"""SELECT * FROM ({_ROWS} WHERE f.scope = '' AND f.origin = 'requested'
             AND f.state = 'open' AND f.due_day <= ?) AS candidate WHERE status = 'open'
             AND NOT EXISTS (SELECT 1 FROM proactive_attention d
                             WHERE d.id = 'requested:' || candidate.id || ':' || candidate.revision)
             AND NOT EXISTS (SELECT 1 FROM proactive_attention d
                             WHERE d.local_day = ? AND d.id LIKE 'requested:%')
             ORDER BY due_day, id LIMIT 1""", (day, day)).fetchone()
    return dict(row) if row else None


def attention_used(conn, day, sid):
    args = (day, sid, sid)
    return bool(conn.execute(
        """SELECT 1 FROM proactive_attention WHERE id NOT LIKE 'requested:%'
           AND (local_day = ? OR (? <> '' AND session_id = ?)) LIMIT 1""", args).fetchone()
        or conn.execute(
            "SELECT 1 FROM experiment_attention WHERE day = ? OR (? <> '' AND session_id = ?) LIMIT 1",
            args).fetchone())
