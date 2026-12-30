"""Connections between two contexts: "when you talk about this here, that other context may matter too".

A connection says only where else to look. It gives no access, files nothing and claims no cause. The sub-agent may propose one from
notes the user approved for the comparison; it is used only after the user accepted it, and only while the notes it rests on still
say so (`ledger.check_link`): one occasion where the user made the connection themself, otherwise two from different conversations.
Pure ranking in `fitting`; the other functions run inside the caller's transaction unless they say otherwise.
"""
import re

from app import db, ledger, recall
from app.memory_index import WEAK

SCOPE_CHARS = 120
VERDICTS = ("propose", "support", "narrow", "challenge", "skip")
MAX_PAIRS = 6                   # looked at in one End session


def ends(a, b):
    return (a, b) if a < b else (b, a)


def clean_scope(text):
    return re.sub(r"\s+", " ", text or "").strip()[:SCOPE_CHARS]


def get(conn, link_id):
    return ledger.row(conn, "link", link_id)


def listed(conn, statuses, context_id=None):
    """Connections with these statuses, oldest first, with their notes: "support" and "contrary" as (ID, text, date)."""
    marks, out = ",".join("?" * len(statuses)), []
    for r in conn.execute(f"SELECT * FROM context_links WHERE status IN ({marks}) AND (? IS NULL OR a_id = ? OR b_id = ?) ORDER BY created_utc, rowid",
                          (*statuses, context_id, context_id, context_id)).fetchall():
        notes = {"support": [], "contrary": []}
        for e in conn.execute("SELECT e.role, o.id, o.text, o.event_date FROM link_evidence e JOIN personal_observations o ON o.id = e.observation_id "
                              "WHERE e.link_id = ? ORDER BY COALESCE(o.event_date, o.recorded_utc)", (r["id"],)):
            notes[e["role"]].append((e["id"], e["text"], e["event_date"]))
        out.append({**dict(r), **notes})
    return out


def between(conn, a, b):
    return [dict(r) for r in conn.execute("SELECT * FROM context_links WHERE a_id = ? AND b_id = ? ORDER BY created_utc", ends(a, b))]


def of_note(conn, observation_id):
    return [r[0] for r in conn.execute("SELECT link_id FROM link_evidence WHERE observation_id = ?", (observation_id,))]


def _add_evidence(conn, link_id, observation_ids, role, op):
    for oid in observation_ids:
        conn.execute("INSERT INTO link_evidence(link_id, observation_id, observation_version, role, commit_id) SELECT ?, id, version, ?, ? "
                     "FROM personal_observations WHERE id = ? AND origin != 'model_inference' ON CONFLICT(link_id, observation_id) DO UPDATE SET "
                     "observation_version = excluded.observation_version, role = excluded.role", (link_id, role, op, oid))


def propose(conn, a, b, scope, support, contrary=(), direct=False, op=None):
    """A suggestion for the user. Without enough notes it is kept out of sight until there are more. One the user declined for this
    very situation, or any after "don't connect these again", stays away. Returns its ID, or None."""
    scope, (a, b) = clean_scope(scope), ends(a, b)
    known = between(conn, a, b)
    if a == b or not scope or any(x["status"] == "blocked" for x in known):
        return None
    same = next((x for x in known if x["scope"].lower() == scope.lower()), None)
    if same and same["status"] == "declined":
        return None
    if same is None:
        lid = db.new_id()
        conn.execute("INSERT INTO context_links(id, a_id, b_id, scope, status, direct, commit_id, created_utc) VALUES(?,?,?,?,'proposed',?,?,?)",
                     (lid, a, b, scope, int(direct), op, db.utc_now()))
    else:
        lid = same["id"]
        if direct and not same["direct"]:
            ledger.revise(conn, "link", lid, {"direct": 1}, op, "agent")
    _add_evidence(conn, lid, support, "support", op)
    _add_evidence(conn, lid, contrary, "contrary", op)
    ledger.check_link(conn, lid, op)
    return lid


def support(conn, link_id, observation_ids, op=None):
    _add_evidence(conn, link_id, observation_ids, "support", op)
    ledger.check_link(conn, link_id, op)


def challenge(conn, link_id, contrary, op=None, pause=True):
    """Notes that speak against it. `pause`: it is not used until the user looks at it again."""
    _add_evidence(conn, link_id, contrary, "contrary", op)
    link = get(conn, link_id)
    if pause and link and link["status"] == "active":
        ledger.revise(conn, "link", link_id, {"status": "proposed"}, op, "agent")


def decide(conn, link_id, status, scope=None):
    """The user's own decision: "active", "declined" or "blocked" (this pair never again). `scope`: their wording of when it holds.
    One operation of its own; returns its ID for Undo."""
    op = db.new_id()
    with conn:
        link = get(conn, link_id)
        if link is None:
            raise ValueError("This connection no longer exists")
        changes = {"status": status, "reviewed_utc": db.utc_now()}
        if scope is not None:
            if not clean_scope(scope):
                raise ValueError("Say in a few words when the two belong together")
            if any(x["id"] != link_id and x["scope"].lower() == clean_scope(scope).lower() for x in between(conn, link["a_id"], link["b_id"])):
                raise ValueError("There is a connection for that situation already")
            changes["scope"] = clean_scope(scope)
        if status == "active":                              # the user decides on the notes as they read now
            conn.execute("UPDATE link_evidence SET observation_version = (SELECT version FROM personal_observations o WHERE o.id = observation_id) "
                         "WHERE link_id = ?", (link_id,))
        if status == "active" and not ledger.enough(ledger.link_support(conn, link_id), link["direct"]):
            raise ValueError("The notes it rests on changed, so there is nothing to connect any more")
        ledger.revise(conn, "link", link_id, changes, op)
        if status == "blocked":
            for x in between(conn, link["a_id"], link["b_id"]):
                if x["id"] != link_id:
                    ledger.revise(conn, "link", x["id"], {"status": "declined"}, op)
    return op


def follow(conn, moved, op=None):
    """After notes moved from one context into another ({note ID: (from, to)}): where they carried a connection, the same one is proposed
    for the new place, if they alone still bear it out. The old one was already checked with the move. Nothing becomes active."""
    touched = {}
    for oid, (source, target) in moved.items():
        for lid in of_note(conn, oid):
            link = get(conn, lid)
            if source in (link["a_id"], link["b_id"]) and link["status"] in ("active", "proposed", "suspended"):
                touched.setdefault((lid, source, target), []).append(oid)
    made = []
    for (lid, source, target), notes in touched.items():
        link = get(conn, lid)
        other = link["b_id"] if link["a_id"] == source else link["a_id"]
        if other == target or not conn.execute("SELECT 1 FROM link_evidence WHERE link_id = ? AND role = 'support' AND observation_id IN "
                                               f"({','.join('?' * len(notes))})", (lid, *notes)).fetchone():
            continue
        contrary = [r[0] for r in conn.execute("SELECT observation_id FROM link_evidence WHERE link_id = ? AND role = 'contrary'", (lid,))]
        good = {r[0] for r in conn.execute("SELECT observation_id FROM link_evidence WHERE link_id = ? AND role = 'support'", (lid,))} & set(notes)
        new = propose(conn, other, target, link["scope"], sorted(good), contrary, link["direct"], op)
        made += [new] if new else []
    return made


# ---------------------------------------------------------------- using one

def fitting(conn, elig, message, sources):
    """{context ID: [(other context ID, scope)]}: accepted connections of `sources` that fit the message, best first. One step only.
    One sentence of the message has to be mostly about the situation, not just name one side: the same demo with a server error is another
    matter. One that looks more like a recorded exception doesn't fit.
    A connection that rests on a note that may not be used here is not mentioned either."""
    sentences, out = [recall._terms(s) - WEAK for s in re.split(r"(?<=[.?!])\s+|\n+", message)], {}
    for n, link in enumerate(listed(conn, ("active",))):
        good = [s for s in ledger.link_support(conn, link["id"]) if s[2] not in elig.notes]
        if len(good) < len(link["support"]) and any(i in elig.notes for i, _, _ in link["support"]) or not ledger.enough(good, link["direct"]):
            continue
        scope = recall._terms(link["scope"]) - WEAK
        known = scope.union(*(recall._terms(t) for _, t, _ in link["support"])) - WEAK
        against = set().union(*(recall._terms(t) for i, t, _ in link["contrary"] if i not in elig.notes)) - WEAK

        def speaks_of_it(said):
            here = said & known
            return bool(said & scope) and len(here) >= 2 and len(said - known - against) <= len(here) \
                and not (said & (against - known) and len(said & against) >= len(here))
        if not any(map(speaks_of_it, sentences)):
            continue
        rank = (-link["direct"], -len({e for e, _, _ in good}), len(link["contrary"]), n)
        for a, b in ((link["a_id"], link["b_id"]), (link["b_id"], link["a_id"])):
            if a in sources and b in elig.allowed:
                out.setdefault(a, []).append((rank, b, link["scope"]))
    return {a: list({b: (b, scope) for _, b, scope in sorted(rows, reverse=True)}.values())[::-1] for a, rows in out.items()}
