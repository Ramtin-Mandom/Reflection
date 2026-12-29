"""Which notes of a matched section are worth sending with a message: the second step after `app/retrieval.py` chose the sections.

`app/recall.py` asks a `Ranker` and keeps everything else: budgets, levels, whole notes, no repetition. A ranker only ever leaves
notes out that recall would have sent. What it leaves out is still counted ("4 other notes in this section are not included"),
and a later message can bring it up.

1. `intent` reads from the wording what kind of answer the message needs. A question for one fact needs little around it; a
   question why something keeps happening needs several experiences, counterexamples included.
2. `points` adds up named signs that a note belongs to the message: names, dates, telling words, the event it relates to, what was
   tried and helped, what was agreed.
3. `keep` takes the notes that come close to the best one, what belongs to them (the rest of the same event, later changes and
   exceptions of the same theme), what is current, and at least a few when nothing stands out: a message and the note
   it needs often share no word. There is no fixed number of notes, and room that isn't needed stays empty.

Fixed rules, no model, no database. `Limits` holds every number.
"""
import re
from dataclasses import dataclass, field

from app import continuity, recall
from app.memory_index import CUT, WEAK, _pairs, whole_words

FACT, AGREEMENT, STRATEGY, FEELING, PATTERN, EVERYTHING, PLAIN = INTENTS = (
    "fact", "agreement", "strategy", "feeling", "pattern", "everything", "plain")


@dataclass(frozen=True)
class Limits:
    # what each sign counts
    telling_word: float = 2.0           # a word few notes of the section have
    word: float = 1.0
    weak_word: float = 0.25             # "Monday", "difficult": supports a match and can't make one
    phrase: float = 1.5                 # two neighbouring topic words
    name: float = 2.0
    known_name: float = 0.5             # a name many notes of the section have: "Tom" in the section about Tom
    year: float = 3.0
    related: float = 1.0                # another wording of the same turning point
    event: float = 1.0                  # times 0 to 4, by how close a note is to the event the message relates to
    when: float = 2.0                   # the season, month or weekday the message names
    alike: float = 1.0                  # "medicine" and "medication": the same first five letters
    earlier_words: float = 0.5          # what the user's last message shares with it, for a message that leans on that one
    fits: float = 1.5                   # the kind of note the message asks for: a strategy, an agreement, a feeling
    # what is kept
    # No note reaches this: the words can't tell which one matters, and all go. A question may turn on one telling word.
    blind: dict = field(default_factory=lambda: {FACT: 2.0, AGREEMENT: 2.0, STRATEGY: 2.0, FEELING: 2.5, PATTERN: 2.5, PLAIN: 2.5})
    most_blind: int = 12                # ... except that a longer section is thinned out: the likelier ones, the newest, the whole period
    again_blind: int = 5                # ... and fewer when the agent has notes of the section already
    enough: float = 2.0                 # a note this strong is kept, however much better the best one is
    current: int = 2                    # the newest notes, for a message that isn't about an earlier time
    floor: float = 1.0                  # below this a note is kept only as company or to reach `least`
    near_best: dict = field(default_factory=lambda: {FACT: 0.5, AGREEMENT: 0.4, STRATEGY: 0.4, FEELING: 0.3, PATTERN: 0.25, PLAIN: 0.4})
    least: dict = field(default_factory=lambda: {FACT: 4, AGREEMENT: 4, STRATEGY: 4, FEELING: 6, PATTERN: 8, PLAIN: 5})
    clear: float = 4.0                  # a best note this strong needs less company
    least_clear: dict = field(default_factory=lambda: {FACT: 2, AGREEMENT: 3, STRATEGY: 3, FEELING: 4, PATTERN: 8, PLAIN: 3})
    deeper: int = 2                     # more for each level: a question about the past, a subject the conversation stays with
    company: int = 2                    # notes of the same event or theme as a kept one


_AGREED = re.compile(r"\b(agree[ds]?|agreement|arranged?|promised?|decided?|decision|settled?|rule|deal|commit(ted)?)\b", re.I)
# "I keep doing that", what is said without exception ("nothing works", "everyone") and what compares ("the longest"): all of it
# calls for more than one experience.
_KEEPS = re.compile(r"\b(keep|kept|keeps) (\w+ing|on)\b|\b(always|every time|again and again|over and over|as usual|never|same (story|thing|old|fear)|"
                    r"nothing|everything|everyone|everybody|nobody|no one|all the time|(the|my) (closest|longest|shortest|worst|biggest|hardest|happiest|lowest|highest|proudest|best)|"
                    r"pattern|habit|usually|tend to|how (many times|often))\b", re.I)
_CANT = re.compile(r"\bi (can'?t|cannot|can not|couldn'?t)\b", re.I)
_HOW_OUT = re.compile(r"\bhow (did|do|can|could) i (get|come|make|manage|deal|cope|handle|stop|calm|sleep|start)\b", re.I)
_BEGAN = re.compile(r"\b(started|began|begun|joined|moved|first|since|opened|founded|enrolled|new)\b", re.I)
_THEN = re.compile(r"\b(after|before|since) (that|this|it|then|him|her|them)\b|\b(and|what) then\b|\bnext\?|\b(before|after|afterwards|later) ?\?", re.I)
_SEASONS = {"spring": ("03", "04", "05"), "summer": ("06", "07", "08"), "autumn": ("09", "10", "11"), "fall": ("09", "10", "11"), "winter": ("12", "01", "02")}
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
_WHEN = re.compile(r"\b(?:(spring|summer|autumn|fall|winter)|(january|february|march|april|june|july|august|september|october|november|december|(?<=in )may)|"
                   r"((?:mon|tues|wednes|thurs|fri|satur|sun)day)s?)\b", re.I)
# Different words for the same person or happening, reduced as `recall._stem` does.
_SAME = {recall._stem(w): recall._stem(group.split()[0]) for group in (
    "mother mum mom mama mummy", "father dad papa daddy", "died die dying dies death", "child children kid kids", "partner boyfriend girlfriend",
    "argued argue argument quarrel fight fought", "ill sick illness", "bought buy buying", "slept sleep sleeping", "owe owed borrowed lent debt loan",
    "paid pay payment", "taught teach teaching teacher", "told tell") for w in group.split()}
_FEELS = re.compile(r"\b(feel|feels|feeling|felt|afraid|scared|scares|worried|worry|anxious|sad|angry|ashamed|guilty|lonely|hopeless|hopeful|overwhelmed|"
                    r"behind|dread\w*|tired|exhausted|stressed|bad about|can'?t (stop|let go))\b", re.I)


def intent(message):
    """The kind of answer a message needs, from its wording alone."""
    text = (message or "").replace("\u2019", "'")
    asks = "?" in text or bool(recall._ASKING.search(text))
    if recall.full_review(text):
        return EVERYTHING
    if _KEEPS.search(text):
        return PATTERN
    if continuity.wanted(text) == continuity.WORKED or _HOW_OUT.search(text):
        return STRATEGY
    if asks and _AGREED.search(text):
        return AGREEMENT
    if _FEELS.search(text) or _CANT.search(text):
        return FEELING
    return FACT if asks else PLAIN


def _terms(text, terms_of=recall._terms):
    return {_SAME.get(w, w) for w in terms_of(text)}


def _times(text):
    """(months, weekdays) the message names, as "07" and "tuesday"."""
    months, days = set(), set()
    for season, month, day in _WHEN.findall(text):
        months |= set(_SEASONS.get(season.lower(), ())) | ({f"{_MONTHS.index(month.lower()) + 1:02d}"} if month else set())
        days |= {day.lower()} if day else set()
    return months, days


class Ranker:
    """For one message. `before`: what the user wrote just before it, for a short message that says little by itself."""

    def __init__(self, message, before="", limits=Limits()):
        self.message, self.limits, self.intent = message, limits, intent(message)
        self.before = before if len(message.split()) <= 12 else ""
        self._read = {}                      # text -> its words; gone with the message

    def _terms_of(self, text):
        if text not in self._read:
            self._read[text] = frozenset(recall._terms(text))
        return self._read[text]

    def points(self, entries):
        """{entry ID: {sign: points}} for the notes of one section."""
        out = self._points(entries, self.message)
        if self.before and (_THEN.search(self.message) or max((sum(p.values()) for p in out.values()), default=0) < self.limits.telling_word):
            earlier = self._points(entries, self.before)
            top = max(earlier.values(), key=lambda p: sum(p.values()), default={})
            if _THEN.search(self.message) and sum(top.values()) >= self.limits.telling_word:
                event = next(e for e in entries if earlier[e.id] is top)
                near = _around(event, entries, "before" if re.search(r"\bbefore\b", self.message, re.I) else "after")
            else:
                near = {}
            for i, p in earlier.items():
                if p or near.get(i):
                    out[i]["earlier words"] = self.limits.earlier_words * sum(p.values()) + self.limits.event * near.get(i, 0)
        return out

    def _points(self, entries, text):
        x = self.limits
        near, event_words = recall._nearness(text, entries, entries, self._terms_of)
        words, years, names = _terms(text) - event_words, recall._YEAR.findall(text), recall._names(text)
        pairs, groups, (months, days) = _pairs(text), recall._points(recall._terms(text) - event_words), _times(text)
        began, starts = bool(recall._ORIGIN.search(text)), {w[:5] for w in words if len(w) >= 5}
        terms = {e.id: _terms(e.text, self._terms_of) for e in entries}
        few, spread = max(2, len(entries) // 10), {}
        named = {e.id: recall._named(names, e.text) for e in entries}
        known = {n for n in names if sum(n in v for v in named.values()) > max(3, len(entries) // 4)}
        for t in terms.values():
            for w in t & words:
                spread[w] = spread.get(w, 0) + 1
        # A long word is known by its beginning alone. When a note has the very word, one that only begins alike isn't as good.
        long, very = {w: f for w, f in whole_words(text).items() if len(w) >= CUT and spread.get(w)}, {}
        for w, forms in long.items():
            very[w] = {e.id for e in entries if w in self._terms_of(e.text) and forms & whole_words(e.text).get(w, set())}
        worth = lambda w, e: x.weak_word if w in WEAK else (  # noqa: E731
            (x.telling_word if len(very[w]) <= few else x.word) if e.id in very[w] else x.weak_word) if very.get(w) else \
            x.telling_word if spread[w] <= few else x.word
        out = {}
        for e in entries:
            own, plain = terms[e.id], self._terms_of(e.text)
            p = {"words": sum(worth(w, e) for w in words & own),
                 "phrases": x.phrase * len(pairs & _pairs(e.text)) if any(a in plain and b in plain for a, b in pairs) else 0, "names": sum(x.known_name if n in known else x.name for n in named[e.id]),
                 "years": x.year * sum(1 for y in years if e.date.startswith(y) or y in e.text), "related": x.related * len(groups & recall._points(plain)) if groups else 0,
                 "event": x.event * near.get(e.id, 0.0),
                 "when": x.when * (e.date[5:7] in months or any(d in e.text.lower() for d in days)),
                 "alike": x.alike * len({w[:5] for w in own - words if len(w) >= 5} & starts)}
            if self.intent == STRATEGY and (e.kind == "strategy" or continuity._EFFECT.search(e.text)) or self.intent == AGREEMENT and _AGREED.search(e.text) \
                    or self.intent == FEELING and (_FEELS.search(e.text) or e.kind == "strategy") \
                    or self.intent == FACT and began and _BEGAN.search(e.text):
                p["fits"] = x.fits
            out[e.id] = {k: v for k, v in p.items() if v}
        return out

    def keep(self, usable, fresh, level=1):
        """([the notes of `fresh` worth sending, best first], points). `usable`: every note of the section; those that aren't in
        `fresh` are with the agent already and count as company."""
        if self.intent == EVERYTHING or not fresh:
            return list(fresh), {}
        x, points = self.limits, self.points(usable)
        total = {i: sum(p.values()) for i, p in points.items()}
        ranked, _ = recall._ranked(fresh, self.message, usable, self._terms_of)
        place = {e.id: n for n, e in enumerate(ranked)}
        ranked.sort(key=lambda e: (-total[e.id], place[e.id]))
        # What the message before says, and that a note is about a feeling at all, orders the notes. It doesn't make one the right one.
        soft = {"earlier words"} | ({"fits"} if self.intent == FEELING else set())
        best = max(sum(v for k, v in p.items() if k not in soft) for p in points.values())
        had = len(usable) > len(fresh)
        if best < x.blind[self.intent]:
            return (ranked if self.intent == PATTERN else _mixed(ranked, (x.again_blind if had else x.most_blind) + x.deeper * (level - 1))), points
        bar = min(x.enough, max(x.floor, x.near_best[self.intent] * best))
        kept = [e for e in ranked if total[e.id] >= bar]
        there = {e.id for e in fresh}
        strong = [e for e in usable if total[e.id] >= bar]
        # One happening, or told in the same conversation: "The other half comes in January".
        events, talks, themes = ({v for s in strong if (v := getattr(s, k))} for k in ("event", "session_id", "theme"))
        together = lambda e: e.event in events or e.session_id in talks  # noqa: E731
        kin = [e for e in ranked[len(kept):] if together(e) or e.theme in themes]
        kin.sort(key=lambda e: (e.stance != "contradict", not together(e), -_day(e)))
        kept += kin[:x.company]
        least = (x.least_clear if best >= x.clear else x.least)[self.intent] + x.deeper * (level - 1)
        if not recall.looks_back(self.message):
            kept += [e for e in sorted(ranked, key=lambda e: e.order, reverse=True)[:x.current] if e not in kept]
        chosen = {e.id for e in kept}
        rest = [e for e in ranked if e.id not in chosen]
        have = len(kept) + sum(e.id not in there for e in usable)
        # Nothing stands out: what is current, and then the best of the rest.
        for e in sorted(rest, key=lambda e: e.order, reverse=True)[:1] + rest:
            if have >= least and kept:
                break
            if e not in kept:
                kept.append(e)
                have += 1
        return kept, points


def _mixed(ranked, count):
    """The first notes of an order, with the newest ones and then the whole period among them."""
    if len(ranked) <= count:
        return ranked
    dated = sorted((e for e in ranked if e.order), key=lambda e: e.order)
    first, rest = ranked[:count // 2], recall._spread(dated) if len(dated) > 1 else dated
    out = first + [e for e in dated[-2:] + rest + ranked if e not in first]
    return list(dict.fromkeys(out))[:count]


def _around(event, entries, side):
    """{entry ID: 0 to 4}: the notes that follow an event, or come before it, the nearest first."""
    at = recall._day_number(event.date) if event.date else None
    away = {e.id: recall._day_number(e.date) - at for e in entries if e.date and e is not event} if at else {}
    near = sorted((i for i, d in away.items() if (d >= 0 if side == "after" else d <= 0)), key=lambda i: (abs(away[i]), i))
    return {i: max(0.0, 4 - 0.5 * n) for n, i in enumerate(near)}


def _day(e):
    return int((e.order or "0").replace("-", "").ljust(8, "0"))
