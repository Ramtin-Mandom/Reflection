"""When something the user told happened, as far as their own words say it. Pure functions with fixed rules, no model.

One rule for notes and Mental State entries alike (`app/session_extract.py`). The sub-agent proposes "now", "past" or "unclear"
and perhaps a date. That is a suggestion: `read` looks at the clause the quote stands in and decides what the words bear out.

- What holds when it is written gets the day of the message: a present state, a habit, a plan or a decision told as one. That
  day says "so it was then", not "it began then".
- What is over gets a date only from the user's words. "I felt calm" has none, however sure the sub-agent is.
- Words date the clause they stand in. A date in another sentence counts only where the story plainly goes on ("I saw Ben
  yesterday. He was tired.") and the sub-agent read it that way too.
- A month stays a month, a year a year, and "last summer" is no day. Where the words leave the year open, there is no date.
- A noun joined on by "of" or "for" doesn't cut a clause off from its time: "I passed the test for the licence on 16 February", if the
  sub-agent read it so too, and "furious about the price today" in any case.
- The end of something ("until the holidays"), its subject ("about the talk on Friday") or something still ahead ("asked him to
  come on Friday") isn't when it happened.

When a note was written down is kept apart from all this (`recorded_utc`); it never stands in for a date that nobody said.
"""
import re
from dataclasses import dataclass
from datetime import date, timedelta

from app import stated_time, tense

PRESENT, PAST, FUTURE, RECURRING, UNCLEAR = "present", "past", "future", "recurring", "unclear"
HOLDS = (PRESENT, FUTURE, RECURRING)                        # true on the day it was written

# Why there is a date, or none. Fixed codes: nothing the user wrote goes into them.
HELD, STATED, CARRIED, NO_WORDS, VAGUE, DIFFERS = "holds_now", "stated", "carried", "no_words", "vague", "differs"


@dataclass(frozen=True)
class Happened:
    kind: str
    date: str = ""                  # YYYY, YYYY-MM or YYYY-MM-DD; "" when the words don't give one
    why: str = NO_WORDS

    @property
    def holds(self):
        return self.why == HELD


_MONTH = stated_time.MONTH
_HABIT = re.compile(r"\b(?:every|each|always|usually|often|sometimes|rarely|most (?:days|nights|mornings|evenings|weeks)|(?:once|twice|\w+ times) an? (?:day|week|month|year)|"
                    rf"on (?:weekdays|weekends)|(?:{'|'.join(stated_time.DAYS)}|morning|afternoon|evening|night)s)\b")
_EACH = re.compile(r"\b(?:every|each|most|always(?: on)?)\s+$")
_USED_TO = re.compile(r"\bused to\b")
# A time that is named without saying which: no date follows, and the story of the sentence before doesn't go on.
_SOME_TIME = re.compile(
    r"\b(?:(?<!at )once(?! (?:again|more|an?)\b)|back then|back when|in those days|at the time|in the past|(?:many|some|a few|several|a couple of) (?:years|months|weeks|days) ago|"
    r"(?<!\w )(?:years|months|weeks|days) ago|long ago|a while ago|the other day|recently|lately|previously|formerly|before that|used to|"
    r"when i (?:was|were|lived|had|started|worked|studied)|as a (?:child|kid|teen\w*|student)|at my (?:old|last|previous|former|first) \w+|"
    r"(?:one|some) (?:day|time|evening|morning|night))\b")
# How the user is, told as of now: "I feel relieved", "I'm still sad". Not what they are doing or where: that may be a story.
_FEELS_NOW = re.compile(r"\bi (?:(?:still|really|just|also|now|already) )?feel\b|\bi(?:'m| am) (?:(?:so|very|really|still|just|quite|also|not|a bit) )*"
                        r"(?!\w+ing\b(?<!feeling)|(?:on|in|at|with|by|from|under|over|near|behind|outside|inside|back|there|here|home|the|a|an|my|to|of|about|off|out|up)\b)\w+")
_JUST_NOW = re.compile(r"\b(?:just now|right now|a (?:moment|minute|second) ago|(?:a few|\w+) minutes ago|(?:half )?an hour ago)\b")
# "I asked her to come on Friday": the weekday or date behind such a verb is what was arranged.
_ARRANGES = re.compile(r"\b(?:ask|invit|agree|promis|decid|plann?|book|arrang|offer|schedul|reserv|fix|mov|postpon|need|want|tell|told|said|say|allow|"
                       r"remind|register|sign|appl|hop|wish|expect)\w*\b|\bwould\b|'d\b")
_COMMITS = re.compile(r"\b(?:decided|promised|agreed|planned|resolved|chose|vowed|arranged)\b")
_TOWARDS = re.compile(r"\b(?:to|by|from|for|until|till|since|before|after|of|than|with|not)\s+(?:the |last |this )?$")
_SEASON = r"(?:spring|summer|autumn|fall|winter)"
_PERIOD = re.compile("|".join((
    rf"(?P<month>\b(?:in|last|this|during|early|late|mid|early in|late in|around|since|until|till|by|from|before|after)[ -](?:the )?{_MONTH}\b(?! \d{{1,2}}\b)(?:(?: of)?,? \d{{4}}\b)?|"
    rf"\b{_MONTH}(?: of)?,? \d{{4}}\b)",
    r"(?P<lastmonth>\b(?:last|this) month\b)", r"(?P<lastyear>\b(?:last|this) year\b)",
    r"(?P<week>\b(?:last|this|this past) week(?:end)?\b)",
    rf"(?P<season>\b(?:last|this|this past|in(?: the)?|during the|over the|early|late) {_SEASON}\b(?:(?: of)? \d{{4}}\b)?)",
    rf"(?P<ago>\b(?:{stated_time._N}|an?|two) (?:weeks?|months?|years?) ago\b)",
    r"(?P<year>\b(?:19|20)\d\d\b(?![-/]\d))",
    r"(?P<feast>\b(?:christmas(?: eve| day)?|new year(?:'s eve|'s day|'s)?|easter|halloween|thanksgiving|hanukkah|passover|ramadan|eid|diwali|nowruz|carnival|"
    r"valentine's day)\b)")))
_ASIDE = stated_time._ASIDE
_LETTER = re.compile(r"[^\W\d_]")


def _month(year, n):
    """The month `n` months before the first of a year's month: (2026, 12) and 3 give "2026-09"."""
    y, m = year
    whole = y * 12 + m - 1 - n
    return f"{whole // 12:04d}-{whole % 12 + 1:02d}"


def _period(m, today):
    """(the month or year it names, or "" when the words leave that open, the longest date a suggestion may keep) of a match."""
    words, kind = m[0], m.lastgroup
    year = re.search(r"\b(?:19|20)\d\d\b", words)
    here = (today.year, today.month)
    if kind == "month":
        n = stated_time.MONTHS.index(re.search(rf"\b{_MONTH}\b", words)[0][:3]) + 1
        if year:
            return f"{year[0]}-{n:02d}", 7
        if n == today.month and not words.startswith("this"):
            return ("", 7) if not words.startswith("last") else (f"{today.year - 1}-{n:02d}", 7)
        return f"{today.year if n <= today.month else today.year - 1}-{n:02d}", 7
    if kind == "lastmonth":
        return _month(here, words.startswith("last")), 7
    if kind == "lastyear":
        return str(today.year - words.startswith("last")), 4
    if kind == "week":
        first = today - timedelta(days=today.weekday() + 7 * ("last" in words or "past" in words))
        last = first + timedelta(days=6)
        first = first + timedelta(days=5) if "weekend" in words else first
        return (first.isoformat()[:7] if first.month == last.month else ""), 7
    if kind == "season":
        if year:
            return year[0], 4
        season = re.search(_SEASON, words)[0]
        begins = {"spring": 3, "summer": 6, "autumn": 9, "fall": 9}.get(season)
        return (str(today.year if today.month >= begins else today.year - 1) if begins else ""), 4
    if kind == "ago":
        n = stated_time._number(words.split()[0])
        if "year" in words:
            return str(today.year - n), 4
        return _month(here, n) if "month" in words else (today - timedelta(days=7 * n)).isoformat()[:7], 7
    if kind == "year":
        return year[0], 4
    return "", 7                                            # a feast: which month it was, only the suggestion tells


def _fits(value, suggested):
    n = min(len(value), len(suggested))
    return bool(value and suggested) and value[:n] == suggested[:n]


class _Message:
    """One message with the day and time it was written."""

    def __init__(self, text, day, time):
        self.t, self.text, self.day, self.time = stated_time._plain(text), text, day, time or "12:00"
        self.today = date.fromisoformat(day)
        self.clauses, at = [], 0                            # [(start, end, number of the sentence, number of the paragraph)]
        for n, m in enumerate(re.finditer(r"[^.!?\n]*(?:[.!?\n](?=\d)[^.!?\n]*)*(?:[.!?\n]+|$)", self.t)):
            if _LETTER.search(m[0]):
                self.clauses += [(a, b, n, self.t.count("\n\n", 0, m.start())) for a, b in stated_time._clauses(self.t, m.start(), m.end()) if _LETTER.search(self.t[a:b])]

    def within(self, start, end):
        """The clauses a quote reaches into, with the part of each that it has."""
        found = [(c, max(c[0], start), min(c[1], end)) for c in self.clauses if c[0] < end and start < c[1] and _LETTER.search(self.t[max(c[0], start):min(c[1], end)])]
        return found or [(c, *c[:2]) for c in self.clauses if c[0] <= start < c[1]][:1]

    def kind(self, a, b):
        """How a clause speaks, and whether its words really say so."""
        verb, part = tense.main(self.t, a, b), self.t[a:b]
        if _USED_TO.search(part):
            return PAST, True
        if verb in (tense.PAST, tense.DONE):
            return PAST, True
        if verb == tense.FUTURE or not verb and re.search(r"\b(?:tomorrow|next (?:week|month|year))\b", part):
            return FUTURE, True
        if verb and _HABIT.search(part):
            return RECURRING, True
        return (PRESENT, True) if verb else (UNCLEAR, False)

    def stated(self, a, b, suggested, says_now):
        """(date, how sure) the words of a clause give to what it tells: the date, or "" with VAGUE or NO_WORDS."""
        part, day = self.t[a:b], ""
        if _JUST_NOW.search(part):
            return self.day, STATED
        arranged = _ARRANGES.search(part)
        found = []
        for x in stated_time._expressions(self.t, a, b, suggested, self.today):
            kinds = {m.lastgroup for m in x[2]}
            past_only = any(m.lastgroup in ("ago", "hours") or m.lastgroup == "dayname" and "tonight" not in m[0] for m in x[2])
            if _TOWARDS.search(self.t[a:x[0]]) or _EACH.search(self.t[a:x[0]]) or arranged and arranged.start() + a < x[0] and not past_only or kinds == {"now"} or "weekend" in kinds:
                continue
            found.append(x)
        days = []
        for x in found:
            for m in x[2]:
                if m.lastgroup == "hours":
                    hours = stated_time._number(m[0].split()[0])
                    days.append((self.day if int(self.time[:2]) >= hours else (self.today - timedelta(days=1)).isoformat(), True))
                elif m.lastgroup in stated_time._DAY_KINDS and (got := stated_time._date(m, self.today)):
                    days.append((got[0].isoformat(), got[2]))
        sure = list(dict.fromkeys(d for d, ok in days if ok))
        if sure:
            return (suggested if suggested in sure else sure[0]), STATED
        if days:                                            # "on Tuesday", said on a Tuesday
            return (suggested, STATED) if suggested in (days[0][0], self.day) else ("", VAGUE)
        weak = []
        for m in stated_time._TOKENS.finditer(self.t, a, b):  # "proud after the concert on Saturday": of that day, if read so
            aside = _ASIDE.search(self.t[a:m.start()])
            if aside and m.lastgroup in stated_time._DAY_KINDS and re.match(r"(?:after|when|while|as)\b", aside[0]) and not arranged:
                got = stated_time._date(m, self.today)
                if got and got[2] and got[0].isoformat() == suggested:
                    return suggested, STATED
        for m in _PERIOD.finditer(part):
            before = part[:m.start()]
            if re.match(r"(?:until|till|by|from|before|after)\b", m[0]) or _TOWARDS.search(before):
                continue
            value, longest = _period(m, self.today)
            tied = bool(_ASIDE.search(before)) and not re.match(r"\s*(?:\w+ )?when\b", part) or bool(arranged and arranged.start() < m.start()) or m[0].startswith("since")
            if value and not tied:
                if value > self.day[:len(value)]:
                    return "", VAGUE                        # still ahead
                return value, STATED
            weak.append((value, longest))
        for value, longest in weak:                         # the words allow it; the suggestion has to say so too
            near = suggested[:4] in (str(self.today.year), str(self.today.year - 1))
            if suggested and (_fits(value, suggested) if value else near):
                return (value if value and len(value) <= len(suggested) else suggested[:longest]), STATED
        if _SOME_TIME.search(part) or weak:
            return "", VAGUE
        # "At noon", "in the evening": of the day of the message, unless the sub-agent read another one.
        if found and not _HABIT.search(part) and says_now | (suggested == self.day):
            return self.day, STATED
        return day, NO_WORDS

    def looks_back(self):
        """Whether any part of the message names an earlier time. What follows may then be a story told in the present."""
        return any(why == VAGUE or found and found != self.day[:len(found)]
                   for found, why in (self.stated(a, b, "", False) for a, b, *_ in self.clauses))

    def carried(self, clause, suggested, says_now):
        """The date of the story that a clause without one goes on with, when the sub-agent took it to be that day too."""
        n, wanted = self.clauses.index(clause), suggested or (self.day if says_now else "")
        if not wanted:
            return ""
        for a, b, s, paragraph in reversed(self.clauses[:n]):
            if paragraph != clause[3]:
                return ""
            found, why = self.stated(a, b, wanted, False)
            kind, _ = self.kind(a, b)
            if kind in HOLDS:                               # "I'm fine today. I lost my job.": another matter
                if s == clause[2]:
                    continue
                return ""
            if why == VAGUE:
                return ""
            if found:
                return found if _fits(found, wanted) else ""
        return ""

    def trailing(self, clause, suggested, says_now):
        """"I washed the car and called Ben yesterday": the day at the end of a sentence with one subject."""
        n, wanted = self.clauses.index(clause), suggested or (self.day if says_now else "")
        for a, b, s, _ in self.clauses[n + 1:]:
            if s != clause[2] or not re.search(r"\band\s*$", self.t[:a]) or re.match(r"\s*(?:i|we|he|she|it|they|you|my|our|his|her|the|then|today|yesterday|now|this)\b", self.t[a:b]):
                return ""
            found, _ = self.stated(a, b, wanted, False)
            if found:
                return found if _fits(found, wanted) else ""
        return ""

    def one(self, clause, a, b, suggested, says_now):
        """What a clause tells. `a`, `b`: the part of it that was quoted."""
        kind, clear = self.kind(a, b)
        if not clear and (a, b) != clause[:2]:
            kind, clear = self.kind(*clause[:2])
        whole = self.t[clause[0]:clause[1]]
        found, why = self.stated(clause[0], clause[1], suggested, says_now)
        n = self.clauses.index(clause)
        if not clear and why == NO_WORDS and n and self.clauses[n - 1][2] == clause[2]:
            before = self.clauses[n - 1]                    # "I felt sad and lonely": the verb stands before the "and"
            return self.one(before, *before[:2], suggested, says_now)
        if kind == PAST and _COMMITS.search(self.t[a:b]) and says_now and why == NO_WORDS:
            return Happened(FUTURE, self.day, HELD)         # "I decided to apply": told as what is planned now
        if kind == PAST or not clear and not says_now:
            if found or why == VAGUE:
                return Happened(kind, found, why)
            got = self.carried(clause, suggested, says_now) or self.trailing(clause, suggested, says_now)
            return Happened(kind, got, CARRIED if got else DIFFERS if suggested or says_now else NO_WORDS)
        if _SOME_TIME.search(whole) and not re.search(r"\b(?:now|today|lately|recently|once an?)\b", whole):
            return Happened(kind, found if found and found != self.day else "", VAGUE)
        return Happened(kind, self.day, HELD)


def read(text, start, end, day, time="", says="now", suggested="", about=""):
    """What `text[start:end]`, quoted from a message of `day` at `time`, tells: a `Happened`.

    `says` and `suggested`: "now", "past" or "unclear" and the date the sub-agent gave, already in a valid form. `about`: its own
    wording of the note, which tells what of a longer quote is meant."""
    message = _Message(text, day, time)
    suggested = "" if not suggested or suggested > day[:len(suggested)] else suggested
    parts = message.within(start, end)
    if not parts:
        return Happened(UNCLEAR)
    if about and len(parts) > 1:
        words = lambda s: {w[:5] for w in re.findall(r"[^\W\d_]{4,}", s.lower())}  # noqa: E731
        said = words(about)
        share = {p: len(words(text[p[1]:p[2]]) & said) / max(len(words(text[p[1]:p[2]])), 1) for p in parts}
        parts = [p for p in parts if share[p] >= 0.5 * max(share.values())] or parts
    told = [message.one(*p, suggested, says == "now") for p in parts]
    lead = next((h for h in told if h.kind != UNCLEAR), told[0])
    if says == "past" and lead.holds and lead.kind == PRESENT and not re.search(r"\b(?:now|today)\b", message.t[start:end]):
        # "I feel relieved", called past and dated today, as the note then says "I felt relieved": both mean this day.
        if not (suggested == day and any(_FEELS_NOW.search(message.t, *c[:2]) for c, _, _ in parts) and not message.looks_back()):
            return Happened(lead.kind, "", DIFFERS)         # the words and the sub-agent disagree: no date
    if lead.holds:
        # A note that also tells of something over must not pass the day of the message off as that one's.
        return next((h for h in told if h.kind == PAST and not h.date), lead)
    return lead
