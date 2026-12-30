"""Which sections a formal message gets background from, decided from three independent signs:

1. the sub-agent's tags (it sees only the message and the names of the sections),
2. what the message has in common with the user's own record (`app/memory_index.py`, on this computer),
3. the sections this conversation was about just before.

Every message uses all three, so a missing tag and a wrong one can both be made good. Three questions are kept apart:
- Is a section mentioned? Any sign says so. The section is remembered as a topic of the message.
- Does it matter for the answer? `score` adds the signs up; below `Config.include` the section is left out.
- Should its notes be sent? A `main` section gets the ordinary, gradually deeper view of `app/recall.py`. A `side` section is
  only touched on: it gets the few notes the message really names, or nothing.

Pure functions, no database and no model. The sections offered here are already the ones the user selected; "no background"
for a session is decided before this module is asked. `trace` holds IDs, kinds of signs and numbers, never text.
"""
import re
from dataclasses import dataclass, field

from app import recall
from app.memory_index import WEAK, definite_words

TAGS, FALLBACK, HYBRID, CONTINUITY = STRATEGIES = ("tags", "fallback", "hybrid", "continuity")


@dataclass(frozen=True)
class Config:
    """Everything that can be tuned. The app uses the defaults; the benchmark compares strategies."""
    strategy: str = CONTINUITY
    # how much each sign counts
    first_tag: float = 1.0
    other_tag: float = 1.0
    unsupported_tag: float = 0.5        # a tag nothing in the record supports, when another section clearly fits the question
    name: float = 1.0                   # somebody or something the notes call by this name
    shared_name: float = 0.5            # ... when the notes of several sections do: which one is meant isn't known
    pair: float = 0.8                   # two neighbouring topic words: "cargo bike"
    theme_word: float = 0.7             # a word several notes of one section share
    distinct_word: float = 0.6          # a word almost no note has; from `common_word` up to this, by `memory_index.rarity`
    definite_word: float = 0.7          # one the message takes as known: "the concert problem"
    common_word: float = 0.1
    spread_word: float = 0.5            # the share left for a word that notes of several sections have
    rare_word: float = 0.4              # ... and at least this for one that one or two notes have, however short the record is
    similar_word: float = 0.8           # the share left for a word that only begins like one of the message
    distinct: float = 0.45              # rarity from which one word alone may lead to a note, when the message asks about the record
    distinct_notes: int = 3             # ... if no more notes than this have it
    turning_point: float = 0.2          # "after university" and "I graduated"
    year: float = 0.2                   # a note from the year the message names
    day: float = 0.5                    # a note from the very day a question names
    section_name: float = 1.0
    only_goal: float = 0.5              # a sign found in goals alone counts this share: such a goal is sent by itself anyway
    asks_record: float = 0.2            # the message asks about the user's own life, added to a section that fits
    follow_up: float = 1.0              # a short follow-up that says nothing of its own stays with the last topics
    recent_topic: float = 0.3
    local_limit: float = 2.0            # local signs never add up to more than this
    # what counts as what
    theme_notes: int = 3
    theme_share: float = 0.75
    clear: float = 0.6                  # local evidence this strong stands on its own
    include: float = 0.7
    beside: float = 0.75                # a further section nobody tagged needs this share of the best score
    beside_tagged: float = 1.0          # ... or this much local evidence, when a tagged section fits the message already
    main: float = 1.0
    max_sections: int = 3
    lean_on_topic: bool = True          # wider rules for a message that leans on the last topic (`leans`); off: as before version 2.1
    rank_notes: bool = True             # whether notes inside a section are chosen by `app/evidence.py`; off: as before version 2.1


@dataclass
class Choice:
    context_id: str
    score: float
    parts: dict                         # sign -> points
    role: str                           # main, side or out
    notes: list = field(default_factory=list)       # a side section: the notes the message names, best first
    lead: list = field(default_factory=list)        # any section: the notes with a word hardly any other has


@dataclass
class Plan:
    choices: list = field(default_factory=list)     # every section with any sign, best first
    follow: list = field(default_factory=list)

    @property
    def topics(self):
        """What the message is about, for the depth of later messages."""
        return [c.context_id for c in self.included()]

    def included(self):
        return [c for c in self.choices if c.role == "main"] + [c for c in self.choices if c.role == "side" and c.notes]


_OWN = re.compile(r"\b(i|i'm|i've|i'd|me|my|mine|myself|we|we've|us|our)\b", re.I)
_FELT = re.compile(r"\b(feel|feels|feeling|felt)\b", re.I)
_THIS_TIME = re.compile(r"\bthis (morning|afternoon|evening|week|weekend|month|year|spring|summer|autumn|fall|winter|time)\b", re.I)
_CONTINUES = re.compile(r"^\W*(and|but|so|also|then|or|because|though|which|who|when|where|why|what about|how about)\b", re.I)


def asks_record(message):
    """Whether the message asks something about the user's own life, so that the record may hold the answer."""
    text = (message or "").replace("\u2019", "'")
    return bool(_OWN.search(text)) and ("?" in text or recall.looks_back(text) or bool(recall._ASKING.search(text)))


def only_reports_feelings(message):
    """Every sentence says how the user felt and nothing is asked. What the feeling was about is mentioned, not in question."""
    parts = [p for p in re.split(r"(?<=[.!?])\s+", message or "") if p.strip()]
    return "?" not in (message or "") and bool(parts) and all(_FELT.search(p) for p in parts)


def continues(message):
    """A short message that goes on with what was said before: "And February will be worse.\""""
    return recall.is_follow_up(message) or len(message.split()) <= 12 and bool(_CONTINUES.search(message))


# "One left.", "The second one went better.", "And on Sunday?", "I did, though.": words that only mean something after another message.
_POINTS_BACK = re.compile(
    r"\b(though|either|neither|anyway|instead|otherwise|(the )?(first|second|third|next|last|other|latter|former) (one|time|half|part)s?|the (rest|others?|same|opposite)|"
    r"(one|two|three|ten|some|none|both|all|half|most|many) (left|of (them|those|it)|is|are|was|were)|there|then|did|didn'?t|(won'?t|will|would|does|don'?t|doesn'?t|do|can|can'?t) ?[.?!]|"
    r"before that|after that|since then|by then|until then|he'?s|she'?s|they'?re|it'?s|he|she|him|her|his|their|them|they|it|that|this)\b", re.I)
_JOINS = re.compile(r"^\W*(and|but|so|also|then|or|because|though)\b", re.I)
_OTHER_TOPIC = re.compile(
    r"\b(different|another|other|new|separate|unrelated) (thing|topic|subject|question|matter|story|note)\b|\bsomething (else|different|completely different)\b|"
    r"\bby the way\b|\bbtw\b|\bone more thing\b|\bchang(e|ing) (of |the )?(topic|subject)\b|\bon (a|an) (other|different|unrelated)\b|\bnow (to|about)\b|"
    r"\b(forget|enough) (it|that|about|of)\b|^\W*enough\W", re.I)


_WEATHER = re.compile(r"\b(it'?s|it is|it was|it has been|is it) (still |so |really |going to )?(rain|snow|storm|pour|sunny|cloudy|windy|foggy|freezing|cold|hot|warm|dark|late|early|"
                      r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|christmas)\w*", re.I)
_MERE_REACTION = re.compile(r"^\W*(that|this|it)('?s| is| was| sounds?| feels?| makes?| helps?| helped)\b", re.I)


def leans(message):
    """Whether a short message only makes sense after the one before it. Never one that announces another topic or ends the
    conversation, and never by its length alone: "The weather is grey." starts something of its own. Used only when neither
    the sub-agent nor the record says what a message is about."""
    text = _THIS_TIME.sub("now", (message or "").replace("\u2019", "'"))
    if len(text.split()) > 12 or _OTHER_TOPIC.search(text) or _WEATHER.search(text) or recall.is_closing(text):
        return False
    terms = recall._terms(text)
    if recall.is_follow_up(text) or continues(text) and (_JOINS.search(text) or _OWN.search(text) or not terms - WEAK) \
            or "?" in text and _OWN.search(text) and not terms - WEAK:
        return True                                       # "Who won the match?" asks about something of its own
    return bool(_POINTS_BACK.search(text)) and (not terms or not terms <= recall._REACTIONS) and not _MERE_REACTION.search(text)


# ---------------------------------------------------------------- the local signs

def distinct_words(found, cfg):
    """The topic words of a message that are written just like that in very few notes, and in few of all: {word: `Rare`}. A name is
    a sign of its own, and a word that says when or how never points at a note."""
    names = {recall._stem(n) for n in found.names}
    return {w: r for w, r in found.rare.items() if r.exact and r.count <= cfg.distinct_notes and r.value >= cfg.distinct
            and w not in WEAK and w not in names}


def _word_points(rare, cfg):
    points = cfg.common_word + (cfg.distinct_word - cfg.common_word) * rare.value * (1 if rare.exact else cfg.similar_word)
    return max(points, cfg.rare_word) if rare.count < cfg.theme_notes else points


def local_scores(found, contexts, message, cfg):
    """{context ID: {sign: points}} from what the index found. A sign counts for a section in proportion to how much of it
    lies there: a name in the notes of two sections says less about either. A word counts by how rare it is among the notes the
    message may use (`memory_index.rarity`)."""
    allowed, scores = {c["id"] for c in contexts}, {}

    def add(cid, sign, points):
        own = scores.setdefault(cid, {})
        own[sign] = own.get(sign, 0.0) + points

    names, definite = {recall._stem(n) for n in found.names}, definite_words(message)
    lone = distinct_words(found, cfg)
    paired = {w for (kind, v) in found.where if kind == "pair" for w in v}
    signs = [(kind, value, ids) for (kind, value), ids in found.where.items()]
    signs += [("alike", w, {i for i in found.where[("word", w)] - r.ids if found.matches[i].record.kind != "overview"}) for w, r in found.rare.items() if r.exact and w not in names and w not in WEAK]
    for kind, value, ids in signs:
        if not ids:
            continue
        rare = found.rare.get(value) if kind == "word" else None
        rows, where, noted = [found.matches[i].record for i in (rare.ids if rare else ids)], {}, set()
        for r in rows:
            for c in r.contexts & allowed:
                where[c] = where.get(c, 0) + 1
                noted |= {c} if r.kind != "goal" else set()
        for c, n in where.items():
            share = n / len(rows) * (1 if c in noted else cfg.only_goal)
            if kind == "name":
                add(c, "name", (cfg.name if share >= cfg.theme_share else cfg.shared_name) * share)
            elif kind == "pair":
                add(c, "phrase", cfg.pair * share / sum(k == "pair" for k, _ in found.where))
            elif kind == "alike":                             # "project" when the message says "projector"
                add(c, "word", cfg.common_word * share)
            elif kind == "point":
                add(c, "turning point", cfg.turning_point * share)
            elif value in names:
                continue                                  # counted as a name
            elif value in WEAK:
                add(c, "word", cfg.common_word * share)
            elif value in definite and len(rows) < cfg.theme_notes:
                add(c, "known thing", cfg.definite_word * share * (0.5 if value in paired else 1.0))
            elif len(rows) >= cfg.theme_notes and share >= cfg.theme_share:
                add(c, "theme", cfg.theme_word * share)
            elif rare.count < cfg.theme_notes and value in lone and len(where) == 2:
                add(c, "word", _word_points(rare, cfg))      # either note can be meant: both come, and the answer can ask
            elif rare.count < cfg.theme_notes:
                add(c, "word", _word_points(rare, cfg) * share * (0.5 if value in paired else 1.0))
            else:
                add(c, "word", max(cfg.common_word, _word_points(rare, cfg) * cfg.spread_word) * share)
    for c in contexts:
        if recall.name_matches(message, [c]):
            add(c["id"], "section name", cfg.section_name)
    for c in allowed:
        when = {m.period for m in found.matches.values() if c in m.record.contexts}
        if "day" in when and ("?" in message or recall.looks_back(message)):
            add(c, "day", cfg.day)
        elif "year" in when:
            add(c, "year", cfg.year)
    return scores


def named_notes(found, context_id, message, lead=()):
    """The notes of a section that a message clearly points at: by a name, a phrase, a known thing, two telling words or, when it
    asks about the record, one that hardly any note has (`lead`)."""
    definite = definite_words(message)

    def strength(m):
        return 2 * len(m.names) + 2 * len(m.pairs) + sum(1 / len(found.where[("word", w)]) for w in m.words)
    rows = [m for m in found.matches.values() if context_id in m.record.contexts and m.record.kind in ("observation", "paragraph")
            and m.record.status == "confirmed" and (m.names or m.pairs or m.words & definite or m.record.id in lead or len(m.words - WEAK) >= 2)]
    return [m.record.id for m in sorted(rows, key=lambda m: (-strength(m), m.record.date, m.record.place, m.record.id))]


@dataclass(frozen=True)
class Strong:
    """A note a question points at so clearly that it counts wherever it is filed."""
    id: str
    contexts: tuple


_WHEN = frozenset(map(recall._stem, "monday tuesday wednesday thursday friday saturday sunday january february march april june july august "
                      "september october november december spring summer autumn winter morning noon afternoon evening night weekend".split()))


def strong_matches(found, message, cfg, limit=3):
    """For a question about the user's own life: the notes with a word hardly any other has, a phrase of the question, or a name
    together with something else it says about them. A name alone, however rare, never opens a section. The strongest first; equal ones
    by their date and then in the order they were recorded."""
    if not asks_record(message):
        return []
    names = {recall._stem(n) for n in found.names}
    lone = {i for r in distinct_words(found, cfg).values() for i in r.ids}
    rows = []
    for i, m in found.matches.items():
        if m.record.kind not in ("observation", "paragraph") or m.record.status not in ("confirmed", "tentative"):
            continue
        telling = (m.words - WEAK | m.words & _WHEN) - names
        if i in lone or m.pairs or m.names and (telling or m.period):
            points = 2 * (i in lone) + 2 * bool(m.pairs) + len(m.names) + len(telling) + bool(m.period)
            rows.append((-points, m.record.date, m.record.place, i, tuple(sorted(m.record.contexts))))
    rows.sort()
    best = -rows[0][0] if rows else 0
    return [Strong(i, contexts) for points, _, _, i, contexts in rows if -points >= max(2, best / 2)][:limit]


# ---------------------------------------------------------------- putting them together

def plan(message, contexts, tags, earlier, found, cfg):
    """`tags`: the sub-agent's sections, best first; None when it wasn't asked or gave no usable answer. `earlier`: the topics
    of the user turns before this one, oldest first. `found`: `MemoryIndex.search`, or None for the reference strategy."""
    allowed = [c["id"] for c in contexts]
    last = [i for i in (earlier[-1] if earlier else ()) if i in allowed]
    if cfg.lean_on_topic and not last and len(earlier) > 1 and asks_record(message) and leans(message):
        # "What did I tell him?" after an "Okay, one moment." still means what came before that. One step back, never more.
        last = [i for i in earlier[-2] if i in allowed]
    tagged = [t for t in tags or () if t in allowed]
    if cfg.strategy == TAGS or cfg.strategy == FALLBACK and tagged:
        follow = last if recall.is_follow_up(message) else []
        chosen = tagged or follow
        return Plan([Choice(i, 1.0, {"tag" if tagged else "recent topic": 1.0}, "main") for i in chosen], follow)
    local = local_scores(found, contexts, message, cfg)
    strength = {c: min(cfg.local_limit, sum(p.values())) for c, p in local.items()}
    asks, back = asks_record(message), recall.looks_back(message)
    clear = {c for c, s in strength.items() if s + (cfg.asks_record if asks else 0)
             + (cfg.recent_topic / 2 if c in last and "?" in message else 0) >= cfg.clear}
    alone = not tagged and not clear
    if cfg.lean_on_topic:
        # A message that says itself what it is about needs no earlier topic beside it, only support for the same one.
        follow = last if alone and leans(message) else [i for i in last if (i in tagged or i in clear) and continues(message)]
    else:
        follow = last if continues(message) else []
    # A question with a word that hardly any note has: those notes are what it asks about, whatever the tag says.
    lone = {i for r in distinct_words(found, cfg).values() for i in r.ids if found.matches[i].record.kind in ("observation", "paragraph")} if asks else set()
    leads = {c: [i for i in sorted(lone, key=lambda i: (found.matches[i].record.place, i)) if c in found.matches[i].record.contexts] for c in clear}
    rows = []
    for c in allowed:
        parts = dict(local.get(c, {}))
        if c in tagged:
            parts["tag"] = cfg.first_tag if c == tagged[0] else cfg.other_tag
            if c not in clear and clear - {c} and (back or asks and c != tagged[0]):
                parts["tag"] = cfg.unsupported_tag
        if asks and c in strength:
            parts["asks"] = cfg.asks_record
        if c in follow:
            parts["recent topic"] = cfg.follow_up if alone else cfg.recent_topic
        elif c in last and (c in tagged or c in clear):
            parts["recent topic"] = cfg.recent_topic / 2
        if not parts:
            continue
        rows.append(Choice(c, round(min(cfg.local_limit, sum(local.get(c, {}).values()))
                                    + sum(parts.get(k, 0) for k in ("tag", "asks", "recent topic")), 3), parts, "out"))
    if not rows and asks and len(allowed) == 1:           # there is only one place the answer could be
        rows = [Choice(allowed[0], cfg.main, {"only section": cfg.main}, "out")]
    rows.sort(key=lambda r: (-r.score, allowed.index(r.context_id)))
    felt = only_reports_feelings(message)
    for n, r in enumerate(rows):
        led = leads.get(r.context_id)
        if r.score < cfg.include and not (r.context_id in clear and (led or not tagged)) or n >= cfg.max_sections:
            continue
        if n and r.context_id not in tagged and not (led and not clear & set(tagged)) and (strength.get(r.context_id, 0) < cfg.beside_tagged if clear & set(tagged)
                                                 else r.score < cfg.beside * rows[0].score):
            continue
        main = n == 0 or r.score >= cfg.main
        if felt and tagged and r.context_id != tagged[0]:      # what a feeling was about is mentioned, not in question
            if r.context_id not in tagged:
                continue
            main = False
        r.role = "main" if main else "side"
        r.lead = led or []
        if not main:
            r.notes = named_notes(found, r.context_id, message, r.lead)
    return Plan(rows, follow)
