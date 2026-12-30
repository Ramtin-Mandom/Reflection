"""What the last conversations left behind, for a message that leans on them without naming anything: "Where were we?", "What
usually works for me?", "What is done and what is only planned?"

Nothing is stored here. `load` reads the last ended formal sessions of the saved record: the notes their End session added
(as they are now), and the questions the sub-agent noted as still open. `pick` chooses a few of them for one message:

- `wanted` decides from the wording whether a message leans on earlier conversations at all, and on what: strategies that
  helped, open matters, the last conversations, or what the user's own record says about them.
- Only notes of the sections the user selected take part. Disputed, archived, deleted and undone ones are gone by themselves,
  and a corrected note has its corrected wording.
- A question from a session's log is used only while every section of that session is selected and every note the session
  added is still there unchanged: otherwise it could bring back what the user took out.
- An intention that a later note reports done is left out. Mental State is never read.
- Several sections that fit equally well each get a turn, so that the answer can ask which one is meant.

The notes go through the ordinary background of their section (`app/recall.py`), with the same review, budget and memory of
what was sent already. Fixed rules, no model.
"""
import functools
import json
import re
from dataclasses import dataclass, field

from app import matching, recall, safety
from app.recall import intends

WORKED, OPEN, LAST, SELF = "worked", "open", "last", "self"
OLDER = 99                       # the "session" of a note from none of the last ones


@dataclass(frozen=True)
class Limits:
    tokens: int = 300
    sessions: int = 3
    notes: int = 3
    questions: int = 3


_WORKED = re.compile(
    r"\b(what|which|anything|something|how)\b[^.?!]*\b(works?|worked|helps?|helped|calms?|calmed|gets? (me|us) (through|going|out|started)|"
    r"got (me|us) (through|going|out|started|back))\b", re.I)
_STUCK = re.compile(
    r"\bi (can'?t|cannot|can not|couldn'?t) (seem to )?(start|begin|get (started|going)|focus|concentrate|finish|move|write|work|sleep|"
    r"settle|calm down)\b|\bi('m| am) (stuck|blocked|frozen|spiral+ing|back at square one)\b|\bback (to|at) square one\b|"
    r"\b(it'?s|it is) happening again\b", re.I)
_OPEN = re.compile(
    r"\b(supposed to|meant to|going to) (do|finish|send|write|call|tell|ask|bring|decide)\b|\bwas i (going|supposed|meant)\b|"
    r"\b(what|which|anything)('s| is| are| was)?\b[^.?!]*\b(open|unfinished|pending|planned|left|outstanding|due|undecided)\b|"
    r"\b(what|did) (did )?(i|we) (promise|commit|plan|intend)\w*\b|\b(what|did) (have i|i) (still )?(not done|left undone|forgotten)\b|"
    r"\bmy (next steps?|to-?dos?|plans?|commitments?|promises)\b", re.I)
_LAST = re.compile(
    r"\bwhere were we\b|\bwhere did (we|i) (stop|leave|get to)\b|\b(last|previous|earlier) (time|session|conversation|chat|talk)s?\b|"
    r"\b(what|how|did|when|which)\b[^.?!]*\b(we|i) (last )?(decide|agree|settle|conclude|learn|discuss|talk about|say|tell you|write)d?\b|"
    r"\b(we|i) (decided|agreed|settled|talked about|discussed|said) (last|before|earlier)\b|\bpick (it |this )?up (again|where)\b|"
    r"\bas (we|i) (said|discussed|agreed)\b", re.I)
_SELF = re.compile(
    r"\bwhat (do|did|have) (we|you) (know|knew|learn\w*|notice\w*|see\w*) about (me|how i|the way i|my)\b|\bknow about (me|how i|the way i)\b|"
    r"\b(how|what|when|why) do i (usually|normally|tend|always|generally|often|best|mostly)\b|\bhow i \w+ best\b|"
    r"\bdo i (usually|normally|tend to|always|generally)\b|\bwhat (am|are) (i|my patterns?) like\b|\bmy (pattern|habit)s?\b", re.I)
# What is left of a question that names nothing once these are taken away.
_EMPTY = frozenset(map(recall._stem, (
    "plan planned planning done open left finish finished unfinished pending outstanding due undecided decide decided work works "
    "worked help helps helped usual usually normally supposed meant only next steps step list still remaining best calm stop "
    "leave question matter matters conversation session talk talked").split()))
_EFFECT = re.compile(
    r"\b(help(s|ed)|work(s|ed) (for me|well|best|again|better)|got me|gets me|calm(s|ed)|(then|so) i could|made it (easier|lighter|possible)|"
    r"easier|eased|worth it|did me good|does me good|made (a|the) difference)\b", re.I)


@dataclass(frozen=True)
class Past:
    """One note from an earlier session. `theme`: the kind of the theme it belongs to ("strategy"), if any."""
    id: str
    ref: str
    text: str
    date: str
    status: str
    contexts: frozenset
    session: int                 # 0: the last session, 1: the one before, ...
    theme: str = ""


@dataclass
class Memory:
    notes: list = field(default_factory=list)
    questions: list = field(default_factory=list)        # [(ref, text)], newest first


@dataclass
class Pick:
    kind: str = ""
    notes: list = field(default_factory=list)            # [Past]
    questions: list = field(default_factory=list)

    def by_context(self, allowed):
        """{section ID: note IDs}. A note of two sections stands in the first one the user selected."""
        out = {}
        for n in self.notes:
            out.setdefault(next(c for c in allowed if c in n.contexts), []).append(n.id)
        return out


# ---------------------------------------------------------------- does the message lean on earlier conversations?

def wanted(message):
    """"worked", "open", "last", "self" or "". A question about the world stays "": without "I", "me" or "we" it must be one
    that names nothing at all ("What is done and what is only planned?")."""
    text = (message or "").replace("\u2019", "'")
    if recall.is_closing(text):
        return ""
    asks = "?" in text or bool(recall._ASKING.search(text))
    if _STUCK.search(text):
        return WORKED
    if not asks:
        return LAST if re.search(r"\bas (we|i) (said|discussed|agreed)\b|\bpick (it |this )?up where\b", text, re.I) else ""
    if not re.search(r"\b(i|me|my|we|us|our)\b", text, re.I) and recall._terms(text) - _EMPTY:
        return ""
    for kind, rule in ((SELF, _SELF), (OPEN, _OPEN), (WORKED, _WORKED), (LAST, _LAST)):
        if rule.search(text):
            return kind
    return ""


def names_nothing(message):
    """Whether the message says nothing that could be looked up."""
    return not recall._terms(message) - _EMPTY


# ---------------------------------------------------------------- reading the record

def load(conn, context_ids, current=None, limits=Limits(), skip=()):
    """The last sessions as `Memory`, from the saved record only. `current`: the session on screen, which the agent knows. `skip`:
    notes that must not be used (`app/eligible.py`)."""
    allowed, out, seen = set(context_ids), Memory(), []
    if not allowed:
        return out
    rows = conn.execute(
        "SELECT c.id, c.session_id, c.record_json, s.context_ids, l.id AS log_id, l.log_json FROM session_commits c "
        "JOIN sessions s ON s.id = c.session_id LEFT JOIN session_logs l ON l.commit_id = c.id AND l.status != 'undone' "
        "WHERE c.undone_utc IS NULL AND s.mode = 'formal' AND s.id != ? ORDER BY c.created_utc DESC, c.rowid DESC LIMIT 30",
        (current or "",)).fetchall()
    later = []                                             # the words of every newer session, to see what was taken up again
    for r in rows:
        if r["session_id"] not in seen and len(seen) == limits.sessions:
            break
        record = json.loads(r["record_json"])
        added = _notes(conn, "o.commit_id = ? OR o.id IN (SELECT record_id FROM personal_evidence WHERE id IN "
                             "(SELECT value FROM json_each(?)))", (r["id"], json.dumps(record.get("evidence", []))), allowed,
                       len(seen) - (r["session_id"] in seen), skip)
        questions = _questions(conn, r, record, allowed)
        if not added and not questions:
            continue
        seen += [r["session_id"]] if r["session_id"] not in seen else []
        out.questions += [q for q in questions if not any(len(recall._terms(q[1]) & w) >= 2 for w in later)]
        out.notes += [n for n in added if n.id not in {x.id for x in out.notes}]
        later += [recall._terms(n.text) for n in added] + [recall._terms(q[1]) for q in questions]
    out.notes = [n for n in out.notes if not (intends(n.text) and _done_since(n, out.notes))]
    return out


def strategies(conn, context_ids, skip=()):
    """Every note about something that was tried and how it went, however old."""
    notes = _notes(conn, "1", (), set(context_ids), OLDER, skip)
    return [n for n in notes if n.theme == "strategy" or _EFFECT.search(n.text)]


def _notes(conn, where, values, allowed, session, skip=()):
    rows = conn.execute(
        "SELECT o.id, o.version, o.text, o.event_date, o.status, i.category, c.context_id FROM personal_observations o "
        "JOIN observation_contexts c ON c.observation_id = o.id LEFT JOIN personal_items i ON i.id = o.item_id AND i.status IN "
        f"('confirmed', 'tentative') WHERE ({where}) AND o.status IN ('confirmed', 'tentative') ORDER BY o.rowid", values)
    found = {}
    for r in rows:
        if r["context_id"] in allowed and r["id"] not in skip:
            found.setdefault(r["id"], (r, []))[1].append(r["context_id"])
    return [Past(i, f"entry:{i}@{r['version']}", r["text"], r["event_date"] or "", r["status"], frozenset(cs), session,
                 r["category"] or "") for i, (r, cs) in found.items()]


def _questions(conn, row, record, allowed):
    """The open questions of a session's log, or none when they might say something that is no longer allowed or true."""
    if not row["log_id"] or not set(json.loads(row["context_ids"] or "[]")) <= allowed:
        return []
    ids = record.get("observations", [])
    # A session whose sections the app chose names them only in its messages and in where its notes were filed.
    about = {r[0] for r in conn.execute("SELECT context_id FROM turn_topics WHERE session_id = ? AND state = 'matched' UNION SELECT "
                                        "context_id FROM observation_contexts WHERE observation_id IN (SELECT value FROM json_each(?))",
                                        (row["session_id"], json.dumps(ids)))}
    if not about <= allowed:
        return []
    kept = conn.execute(f"SELECT COUNT(*) FROM personal_observations WHERE id IN ({','.join('?' * len(ids))}) AND version = 1 "
                        "AND status IN ('confirmed', 'tentative')", ids).fetchone()[0]
    if kept != len(ids):
        return []
    lines = json.loads(row["log_json"] or "{}").get("questions") or []
    return [(f"log:{row['log_id']}#{n}", q) for n, q in enumerate(lines) if not safety.danger_cue(q)]


def _done_since(note, notes):
    """Whether a later note reports the thing done: it shares two topic words and says "finished", "sent" and the like, or
    most of the words."""
    words = recall._terms(note.text)
    for n in notes:
        if n.session < note.session and not intends(n.text) and not matching.NOT_DONE.search(n.text):
            shared = len(words & recall._terms(n.text))
            if shared >= 2 and (matching.DONE_WORDS.search(n.text) or shared >= 0.6 * len(words)):
                return True
    return False


# ---------------------------------------------------------------- choosing

def pick(message, kind, memory, tried, sections, delivered=(), limits=Limits()):
    """A few notes and open questions for a message of this `kind`. `sections`: the section IDs that may contribute, in the
    order of their relevance. `tried`: `strategies`."""
    terms = functools.cache(recall._terms)           # each note is looked at several times
    words, delivered, order = terms(message) - _EMPTY, set(delivered), {c: n for n, c in enumerate(sections)}
    pool = {n.id: n for n in memory.notes}
    if kind in (WORKED, SELF):
        pool.update({n.id: pool.get(n.id, n) for n in tried})
    pool = [n for n in pool.values() if n.contexts & order.keys() and n.ref not in delivered]
    named = [n for n in pool if words & terms(n.text)]
    if named:                          # the message says what it is about: that, and what was said along with it, is enough
        with_it = {n.session for n in named} - {OLDER}
        pool = [n for n in pool if n in named or n.session in with_it]
    elif kind == WORKED:
        known = {n.id for n in tried}
        pool = [n for n in pool if n.id in known]

    def value(n):
        shared = len(words & terms(n.text))
        fits = {WORKED: n.theme == "strategy", OPEN: intends(n.text), SELF: bool(n.theme)}.get(kind, False)
        return (shared, fits, n.status == "confirmed", -n.session, n.date, n.id)

    queues = {}
    for n in sorted(pool, key=value, reverse=True):
        queues.setdefault(min(n.contexts & order.keys(), key=order.get), []).append(n)
    out, left = Pick(kind), limits.tokens
    turn = sorted(queues, key=lambda c: (tuple(-x if isinstance(x, (int, bool)) else 0 for x in value(queues[c][0])[:3]), order[c]))
    while queues and len(out.notes) < limits.notes:        # the sections take turns
        for c in [c for c in turn if c in queues]:
            n = queues[c].pop(0)
            if not queues[c]:
                del queues[c]
            size = recall.tokens(n.text) + 12
            words_n = terms(n.text)
            repeats = any(len(words_n & terms(m.text)) >= 0.7 * len(words_n | terms(m.text))
                          and intends(n.text) == intends(m.text) for m in out.notes)
            if size <= left and not repeats and len(out.notes) < limits.notes:
                out.notes.append(n)
                left -= size
    if kind in (OPEN, LAST):
        for ref, text in memory.questions:
            size = recall.tokens(text) + 4
            if ref not in delivered and size <= left and len(out.questions) < limits.questions:
                out.questions.append((ref, text))
                left -= size
    return out
