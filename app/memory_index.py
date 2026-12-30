"""The Personal Memory Index: finds what the user's own record says about a message, on this computer, without a model.

The sub-agent sees a message and the names of sections, so it can't know who somebody is. The record does. This index holds, for
every note, paragraph, overview, goal and named theme of the sections, the words, neighbouring word pairs, names, turning
points and dates it mentions, together with its stable ID, version, sections, kind, date, status and origin.

- It lives in memory only and belongs to one database connection. Nothing derived is written to disk, so there is nothing
  extra to migrate, back up, export or delete, and a restored database starts with a new index.
- How rare a word is (`rarity`) is worked out for each message from the records it may use. It is never stored, so there is no
  statistic that could be out of date or that could tell something about a section the message may not use.
- `refresh` compares the version of every record with what is indexed and reads only what is new or different. Whoever
  changed the record (a correction, Undo, a deleted section, another connection), the next search sees it.
- `search` looks only at sections the caller allows. Rarity of words is counted among those too, so a section that isn't
  allowed can't even influence the order. Disputed and archived records, stale overviews and finished goals are left out.
- Mental State is never indexed. Session-only chats live in another database that is never read here.
- Names are words the user wrote with a capital inside a sentence; an alias counts only when a note states it ("Robert, also
  called Rob"). Nothing is guessed.

A plain dictionary of words is used on purpose. SQLite's FTS5 was measured for the same lookup and was slower at 1,000 and at
10,000 notes, and it would order results differently on a computer without it (docs/deep_testing/personal_model_retrieval_v2.md).
"""
import math
import re
from dataclasses import dataclass, field

from app import clock, personal_repo, recall, stated_time

_ALIAS = re.compile(r"\b([A-Z][^\W\d_]+)\b,? (?:\(?(?:also (?:called|known as)|aka|a\.k\.a\.|known as|called|nicknamed|short for|"
                    r"(?:whom|who|that) (?:i|we|everyone) calls?|(?:i|we|everyone) calls? (?:him|her|them))) "
                    r"(?:just |simply )?[\"“']?([A-Z][^\W\d_]+)", re.I)


@dataclass(frozen=True)
class Record:
    id: str                       # stable: a note's ID, "overview-<section>", "goal:<id>", "theme:<id>"
    ref: str                      # what a request calls it ("entry:<id>@<version>"); "" for a theme, which is never sent itself
    kind: str                     # observation, paragraph, overview, goal or theme
    contexts: frozenset
    date: str
    status: str
    origin: str
    words: frozenset              # reduced topic words
    whole: tuple                  # the uncut form of the long ones: "projector" and "project" begin alike and are different things
    pairs: frozenset              # neighbouring topic words
    names: frozenset              # what the note uses as a name, lower case
    capitals: frozenset           # every capitalised word, lower case: a known name may also start a sentence
    points: frozenset             # turning points (recall.py)
    notes: tuple = ()             # a theme: the notes grouped under it
    place: int = 0                # its place in the order of recording, which settles a tie; an ID is random


CUT = 6                           # letters `recall._stem` leaves
COPIES = 50                       # up to this many records with a word are compared with each other
NOTHING = frozenset()             # shared, so that a search over many notes makes few objects


@dataclass
class Match:
    record: Record
    names: frozenset = NOTHING    # read only, like the others
    pairs: frozenset = NOTHING
    words: frozenset = NOTHING
    points: frozenset = NOTHING
    period: str = ""              # "day" or "year": the message names the time this note is from


@dataclass
class Found:
    """What a message has in common with the allowed sections."""
    matches: dict                 # record ID -> Match
    total: int                    # allowed records
    where: dict                   # ("name" | "pair" | "word" | "point", value) -> {record IDs}
    names: dict                   # a known name in the message -> {section ID: how many notes mention it}
    rare: dict = field(default_factory=dict)      # a topic word of the message -> `Rare`


@dataclass(frozen=True)
class Rare:
    """One topic word of a message in the allowed records."""
    ids: frozenset                # the records that have this very word, or, if none has, one that begins alike
    count: int                    # how many different ones: a copy of a note, or an overview that retells it, is none
    value: float                  # `rarity`
    exact: bool


def rarity(total, count):
    """How telling a word is that `count` of `total` records have, from 0 (all do) towards 1. This is the inverse document
    frequency ln((N + 1) / (df + 1)) + 1, without its constant and as a share of the most it can be for N records. So it is
    bounded, and in a very small record no word counts as rare: one of two records gives 0.37, one of a thousand 0.90."""
    return max(0.0, math.log((total + 1) / (count + 1)) / math.log(total + 1)) if total > 0 else 0.0


def topic_words(text):
    """The topic words of a text in order, for pairs."""
    words = re.findall(r"([^\W\d_]+)(?:'[^\W\d_]+)?", (text or "").replace("\u2019", "'").lower())
    return [recall._stem(w) if len(w) >= 3 and w not in recall._COMMON else None for w in words]


def whole_words(text):
    """{reduced topic word: its uncut forms}. A piece of an identifier or of a number ("x9k", "40ab") isn't a word."""
    out = {}
    for w in re.findall(r"(?<![\w-])([^\W\d_]{4,})(?![\w])", (text or "").replace("\u2019", "'").lower()):
        if w not in recall._COMMON:
            out.setdefault(recall._stem(w), set()).add(recall._reduce(w))
    return out


def _pairs(text):
    words = topic_words(text)
    return frozenset((a, b) for a, b in zip(words, words[1:]) if a and b and a != b and not {a, b} & WEAK)


def definite_words(message):
    """Topic words the message takes as known: "the concert problem", not "a concert" or "my neighbour's dog"."""
    return {w for m in _DEFINITE.finditer(message or "") for w in topic_words(m[1]) if w and w not in WEAK}


# Capitalised words that name nobody.
_NOT_NAMES = frozenset("new old great big north south east west saint christmas easter".split())
# Words that say when, how much or how, never what: they support a match and can't make one.
WEAK = frozenset(map(recall._stem, (
    "monday tuesday wednesday thursday friday saturday sunday january february march april may june july august september "
    "october november december spring summer autumn winter morning noon afternoon evening night weekend "
    "second third two three four five six seven eight nine ten twenty hundred thousand early late ago "
    "though although however else also ever everyone someone somebody anyone nobody person people question random story "
    "honestly basically literally definitely totally simply absolutely obviously apparently exactly roughly nearly hopefully suddenly "
    "help usual usually plan planned finish finished leave left open matter "
    "change changed mind idea reason point kind sort whole ask asked talk say call called stay happy still big small end ending problem "
    "bad worse better best new old different difficult hard easy nice").split()))
_DEFINITE = re.compile(r"\b(?:the|that|those|these|which) ((?:[^\W\d_]+[ -]){0,2}[^\W\d_]+)", re.I)


def _record(rid, ref, kind, contexts, text, date="", status="confirmed", origin="user_entry", notes=(), place=0):
    words, said = recall._terms(text), recall._names(text)
    return Record(rid, ref, kind, frozenset(contexts), date, status, origin, frozenset(words),
                  tuple(sorted(w for forms in whole_words(text).values() for w in forms if len(w) >= CUT)), _pairs(text),
                  frozenset(n.lower() for n, inside in said.items() if inside) - _NOT_NAMES, frozenset(map(str.lower, said)),
                  frozenset(recall._points(words)), tuple(notes), place)


class MemoryIndex:
    def __init__(self, conn):
        self.conn = conn
        self.records = {}
        self._seen, self._sources, self._aliases = None, {}, {}      # source -> (its version, [record IDs])
        self._having = {}                                            # an uncut word -> the IDs of the records that have it
        self._rows, self._stamps = None, {}                          # the notes as last read, and what was made of them

    # ------------------------------------------------------------------ staying current
    def refresh(self):
        """Reads what is new or different since the last time. Returns how many sources that were."""
        now = (self.conn.total_changes, self.conn.execute("PRAGMA data_version").fetchone()[0])
        if now == self._seen:
            return 0
        current = {**self._notes(), **self._sections(), **self._goals(), **self._themes()}
        gone = [k for k in self._sources if k not in current]
        changed = [k for k, stamp in current.items() if k not in self._sources or self._sources[k][0] != stamp]
        for k in gone + changed:
            for rid in self._sources.pop(k, (None, ()))[1]:
                for w in self.records.pop(rid).whole:
                    self._having[w].discard(rid)
                    if not self._having[w]:
                        del self._having[w]
                self._aliases.pop(rid, None)
        texts = self._note_texts([k[1] for k in changed if k[0] == "note"])
        for k in changed:
            rows = getattr(self, f"_load_{k[0]}")(k[1], current[k], texts)
            for r, text in rows:
                self.records[r.id] = r
                for w in r.whole:
                    self._having.setdefault(w, set()).add(r.id)
                said = {(a.lower(), b.lower()) for a, b in _ALIAS.findall(text) if a[0].isupper() and b[0].isupper()}
                if said:
                    self._aliases[r.id] = said
            self._sources[k] = (current[k], [r.id for r, _ in rows])
        # What was read inside a transaction may still be rolled back, which no counter would show.
        self._seen = None if self.conn.in_transaction else now
        return len(gone) + len(changed)

    def _notes(self):
        cur = self.conn.cursor()
        cur.row_factory = None                    # plain tuples: most messages change no note, and comparing these is quick
        rows = cur.execute(
            "SELECT o.id, o.version, o.status, o.event_date, o.origin, o.rowid, c.context_id FROM personal_observations o "
            "JOIN observation_contexts c ON c.observation_id = o.id WHERE o.status IN ('confirmed', 'tentative') ORDER BY o.rowid").fetchall()
        if rows != self._rows:
            found = {}
            for r in rows:
                found.setdefault(("note", r[0]), (r[1], r[2], r[3] or "", r[4], r[5], []))[5].append(r[6])
            self._rows, self._stamps = rows, {k: (*v[:5], tuple(sorted(v[5]))) for k, v in found.items()}
        return self._stamps

    def _note_texts(self, ids):
        out = {}
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            out.update((r[0], r[1]) for r in self.conn.execute(
                f"SELECT id, text FROM personal_observations WHERE id IN ({','.join('?' * len(part))})", part))
        return out

    def _load_note(self, oid, stamp, texts):
        version, status, day, origin, place, contexts = stamp
        return [(_record(oid, f"entry:{oid}@{version}", "observation", contexts, texts[oid], day, status, origin, place=place), texts[oid])]

    def _sections(self):
        return {("section", r[0]): tuple(r[1:]) for r in self.conn.execute(
            "SELECT c.id, c.version, v.version, v.stale, v.through_version, v.origin FROM contexts c "
            "LEFT JOIN section_views v ON v.context_id = c.id")}

    def _load_section(self, cid, stamp, texts):
        context = dict(self.conn.execute("SELECT * FROM contexts WHERE id = ?", (cid,)).fetchone())
        out = [(_record(e.id, e.ref, "paragraph", (cid,), e.text, e.date, place=n), e.text) for n, e in enumerate(personal_repo.body_entries(context))]
        view = personal_repo.overview(self.conn, context)
        if view and not view["stale"]:
            rid = f"overview-{cid}"
            out.append((_record(rid, f"entry:{rid}@{view['version']}", "overview", (cid,), view["overview"],
                                origin=view["origin"]), view["overview"]))
        return out

    def _goals(self):
        found = {}
        for r in self.conn.execute(
                "SELECT g.id, g.text, g.outcome, g.status, c.context_id FROM goals g JOIN goal_contexts c ON c.goal_id = g.id "
                "WHERE g.status IN ('active', 'paused')"):
            found.setdefault(r[0], (r[1], r[2], r[3], []))[3].append(r[4])
        steps = {}
        for r in self.conn.execute("SELECT goal_id, title FROM milestones ORDER BY goal_id, position, rowid"):
            steps.setdefault(r[0], []).append(r[1])
        return {("goal", k): (*v[:3], tuple(sorted(v[3])), tuple(steps.get(k, ()))) for k, v in found.items()}

    def _load_goal(self, gid, stamp, texts):
        text = ". ".join(x for x in (stamp[0], stamp[1], *stamp[4]) if x)
        return [(_record(f"goal:{gid}", f"goal:{gid}", "goal", stamp[3], text), text)]

    def _themes(self):
        """Named themes and strategies ("Fifteen minutes of sorting paper") lead to the notes grouped under them."""
        found = {}
        for r in self.conn.execute(
                "SELECT i.id, i.version, i.title, i.status, c.context_id FROM personal_items i JOIN personal_contexts c "
                "ON c.item_id = i.id WHERE i.status IN ('confirmed', 'tentative')"):
            found.setdefault(r[0], (r[1], r[2], r[3], []))[3].append(r[4])
        notes = {}
        for r in self.conn.execute("SELECT item_id, id FROM personal_observations WHERE item_id IS NOT NULL AND status IN "
                                   "('confirmed', 'tentative') ORDER BY rowid"):
            notes.setdefault(r[0], []).append(r[1])
        return {("theme", k): (*v[:3], tuple(sorted(v[3])), tuple(notes[k])) for k, v in found.items() if k in notes}

    def _load_theme(self, iid, stamp, texts):
        return [(_record(f"theme:{iid}", "", "theme", stamp[3], stamp[1], status=stamp[2], origin="model_inference",
                         notes=stamp[4]), stamp[1])]

    def filled(self, context_ids, blocked=NOTHING, skip=NOTHING):
        """Those of the sections in which a usable record is filed. The other arguments are those of `search`."""
        self.refresh()
        return {c for r in self.records.values() if r.kind != "theme" and r.contexts.isdisjoint(blocked) and r.id not in skip for c in r.contexts} & set(context_ids)

    # ------------------------------------------------------------------ searching
    def search(self, message, context_ids, blocked=NOTHING, skip=NOTHING):
        """What the message shares with the allowed sections (`Found`). Nothing outside them is looked at. `blocked`: sections whose
        records stay out even if an allowed one has them too. `skip`: record IDs to leave out (`app/eligible.py`)."""
        self.refresh()
        allowed = set(context_ids)
        rows = [r for r in self.records.values() if r.contexts & allowed and r.contexts.isdisjoint(blocked) and r.id not in skip]
        words, pairs, whole = recall._terms(message), _pairs(message), whole_words(message)
        points = recall._points(words)
        said = {w.lower() for w in re.findall(r"[^\W\d_]{2,}", message) if w[0].isupper() or w.lower() not in recall._COMMON}
        known = {n for r in rows if not said.isdisjoint(r.names) for n in said & r.names}
        same = {}                                    # an alias a note of an allowed section states, both ways
        for r in rows:
            for a, b in self._aliases.get(r.id, ()):
                same.setdefault(a, set()).add(b)
                same.setdefault(b, set()).add(a)
        named = {n: {n, *same.get(n, ())} for n in said & (known | same.keys())}
        years, days = set(recall._YEAR.findall(message)), {
            a for a, b in stated_time.days_named(message, clock.today()) if a == b}
        out, where = {}, {}
        anyone = set().union(*named.values()) if named else set()
        for r in rows:
            if (words.isdisjoint(r.words) and anyone.isdisjoint(r.capitals) and points.isdisjoint(r.points) and pairs.isdisjoint(r.pairs)
                    and r.date not in days and r.date[:4] not in years):
                continue                          # most notes have nothing in common with a message
            m = Match(r, {n for n, all_ in named.items() if all_ & r.capitals} if named else NOTHING, pairs & r.pairs or NOTHING,
                      words & r.words or NOTHING, points & r.points or NOTHING, "day" if len(r.date) == 10 and r.date in days
                      else "year" if r.date[:4] in years else "")
            if m.names or m.pairs or m.words or m.points or m.period:
                out[r.id] = m
                for kind, values in (("name", m.names), ("pair", m.pairs), ("word", m.words), ("point", m.points)):
                    for v in values:
                        where.setdefault((kind, v), set()).add(r.id)
        names = {n: {} for n in named}
        for n in named:
            for rid in where.get(("name", n), ()):
                for c in self.records[rid].contexts & allowed:
                    names[n][c] = names[n].get(c, 0) + 1
        return Found(out, len(rows), where, names, {w: self._rare(w, whole.get(w, ()), where[("word", w)], len(rows))
                                                    for w in words if ("word", w) in where})

    def _rare(self, word, forms, ids, total):
        if len(word) < CUT:                                       # nothing was cut off, so it is the very word everywhere
            same = frozenset(ids) if forms else NOTHING
        else:                                                     # `ids` are allowed ones only
            same = frozenset().union(*(ids & self._having.get(f, NOTHING) for f in forms))
        ids = same or frozenset(ids)
        if len(ids) <= COPIES:                                    # an overview retells the notes: it is no further occurrence
            ids = frozenset(i for i in ids if self.records[i].kind != "overview") or ids
        count = len({self.records[i].words for i in ids}) if len(ids) <= COPIES else len(ids)
        return Rare(ids, count, rarity(total, count), bool(same))
