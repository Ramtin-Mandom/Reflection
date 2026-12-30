"""When a feeling was felt, as the user's own message says it. Pure functions, no model.

A message has a time of its own: when it was written. What it reports may lie elsewhere ("by noon I was irritable",
"yesterday evening I felt lonely"). `read` finds the words that date one feeling and resolves them against the local
day and time of the message:

- An exact time is used only when one is stated. "This morning" and "earlier" stay words without a time.
- "By", "around", "between 2 and 4 pm" and the like keep their wording next to the time they name.
- A time that belongs to something else ("sad about the meeting at 3 pm"), a habit ("every evening") or an earlier
  period ("last year") is not read here.
- What can be read in two ways, or would lie in the future, is not decided: the result says that it isn't certain.
"""
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app import tense as verbs_of

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|" \
        r"nov(?:ember)?|dec(?:ember)?)"
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
NUMBERS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), start=1)}
NUMBERS.update(a=1, an=1)
_N = r"(?:\d{1,2}|" + "|".join(w for w in NUMBERS if len(w) > 2) + ")"
# Where a part of the day starts. Used to sort an entry that names one, never shown or stored as its time.
PART_START = {"morning": "05:00", "afternoon": "12:00", "evening": "17:00", "night": "21:00"}
WORDS_CHARS = 60


@dataclass(frozen=True)
class Stated:
    day: str
    end_day: str | None = None
    time: str | None = None       # HH:MM, only when the user named a clock time
    words: str = ""               # their wording when the time is not exact: "by noon", "this morning"
    certain: bool = True


_QUALIFIER = r"(?:just |shortly |right )?(?:at about|at around|at|by|around|about|towards?|before|after|from|since|until|till)"
_PART_HOUR = r"(?:half past |(?:a )?quarter (?:past|to) )"
_HOUR = rf"(?:{_PART_HOUR}?{_N}(?:[:.]\d\d)?)"
_AP = r"(?:am|pm)"
_TOKENS = re.compile("|".join((
    rf"(?P<span>\b(?:(?:between|from) {_HOUR}(?: ?{_AP})?|{_HOUR}(?: ?{_AP})?(?= ?[-\u2013])) ?(?:and|to|until|till|[-\u2013]) ?"
    rf"{_HOUR} ?{_AP}\b)",
    rf"(?P<clock>(?:\b{_QUALIFIER} )?\b(?:noon|midday|midnight|{_HOUR} ?{_AP}\b|{_HOUR} o'clock(?: {_AP})?|\d\d?:\d\d))",
    rf"(?P<bare>\b(?:at about|at around|at|by|around) {_PART_HOUR}?{_N}\b(?! ?(?:years?|days?|hours?|minutes?|weeks?|months?|people|%|percent))"
    r"(?![\d:.]*\d))",
    rf"(?P<hours>\b{_N} hours? ago\b)",
    r"(?P<dayname>\b(?:the day before yesterday|yesterday|last night|today|tonight|this (?:morning|afternoon|evening)))\b",
    rf"(?P<ago>\b(?:{_N}|a) days? ago\b)",
    r"(?P<weekend>\blast week(?:end)?\b)",
    rf"(?P<weekday>\b(?:on |last |this past |past )?(?:{'|'.join(DAYS)})\b)",
    rf"(?P<iso>\b(?:on )?\d{{4}}-\d\d-\d\d\b)",
    rf"(?P<date>\b(?:on )?(?:the )?(?:\d{{1,2}}(?:st|nd|rd|th)?(?: of)? {MONTH}|{MONTH} \d{{1,2}}(?:st|nd|rd|th)?)\b(?:,? \d{{4}}\b)?)",
    r"(?P<part>\b(?:(?:in|during) the |that |all |late |early )*(?:morning|afternoon|evening|night|day)\b(?! (?:shift|class|job)))",
    r"(?P<earlier>\bearlier(?! (?:than|this (?:week|month|year)))\b)",
    r"(?P<now>\b(?:right now|just now|at the moment|currently|now)\b)"))
    , re.I)
_AND = re.compile(r";|,?\s+(?:but|then|while|whereas|although|though|yet|and)\b|\s[-\u2013\u2014]\s")
# What follows one of these is about something other than the time of the feeling.
_ASIDE = re.compile(r"\b(?:about|because|after|before|when|while|until|that|which|who|of|over|for|if|as|like|than)\b[^,]*$")
# These only join a noun to the one before it: "the price of the van today" is still about today. See `_joined`.
_JOINT = re.compile(r"\b(about|over|of|for)\s+([^,]*)$")
_FIRM = re.compile(r"\b(?:because|after|before|when|while|until|that|which|who|if|as|like|than)\b[^,]*$")
_BARE = re.compile(r"(?:\s|\b(?:the|a|an|this|that|last|next|on|at|in|by|from|my|our)\b)*$")
# "I bought a dress for the wedding on Saturday": what something is got ready for has a day of its own.
_READIES = re.compile(r"\b(?:b[ou]y|bought|made|make|bak|cook|pack|prepar|practi[sc]|train|rehears|sav|search|look|wait|paid|pay|order|wrote|write|collect|shop|sew|knit|"
                      r"work|study|studied|learn|dress|got|get|need|book)\w*\b")
_PAST = re.compile(r"\b(?:felt|was|were|wasn't|got|became|had|started|began|went|turned|woke|made|grew|did|stayed|cried|wanted)\b")
_PRESENT = re.compile(r"\b(?:feel|feels|i'm|i am|is|are|do|don't|want|makes?)\b")
_PERFECT = re.compile(r"\b(?:i've|i have|has|have) (?:\w+ )?(?:been|felt|had)\b")
_KINDS = {verbs_of.PAST: "past", verbs_of.DONE: "past", verbs_of.PERFECT: "perfect", verbs_of.PRESENT: "present"}
_FUTURE = re.compile(r"\b(?:tomorrow|will|won't|i'll|going to|gonna)\b")
_SAME_SUBJECT = re.compile(r"[\s,]*(?:then |still |even |just )?(?:felt|was|got|became|started|began|stayed)\b")    # "... and felt"
_SUBJECT = re.compile(r"^[\s,]*(?:i|we|he|she|they|it|things|everything|my)\b")
_COARSE = re.compile(
    r"\b(?:every|each|always|usually|often|sometimes|used to|back then|(?:last|this|that|next) (?:month|year|summer|winter|spring|"
    r"autumn|fall)|in (?:19|20)\d\d|(?:weeks?|months?|years?) ago|when i (?:was|were)|as a (?:child|kid|teenager)|once|"
    rf"(?:{'|'.join(DAYS)}|morning|afternoon|evening|night)s)\b|\b(?:in|last|since) {MONTH}\b(?! \d)")


def _plain(text):
    """Lower case at the same length, with a.m. and p.m. as am and pm so that their dots end no sentence."""
    t = text.replace("\u2019", "'").lower()
    t = t if len(t) == len(text) else "".join(c.lower() if len(c.lower()) == 1 else c for c in text.replace("\u2019", "'"))
    return re.sub(r"\b([ap])\.\s?m\b(\.?)", lambda m: (m[1] + "m").ljust(len(m[0])), t)


def _sentence(t, at):
    ends = [m.start() for m in re.finditer(r"[.!?\n](?!\d)", t)]
    return max((e + 1 for e in ends if e < at), default=0), min((e for e in ends if e >= at), default=len(t))


def _clauses(t, begin, end):
    """[(start, end)] of the parts of a sentence, never cut inside a statement of time ("between 2 and 4 pm")."""
    inside = [m.span() for m in _TOKENS.finditer(t, begin, end)]
    cuts = [m for m in _AND.finditer(t, begin, end) if not any(a < m.end() and m.start() < b for a, b in inside if a != m.end())]
    starts = [begin, *(m.end() for m in cuts)]
    return list(zip(starts, [*(m.start() for m in cuts), end]))


def _joined(t, a, x, suggested, today):
    """Whether a time behind "of", "for", "about" or "over" and a noun still dates the clause. "Today" does: whichever of the two it
    belongs to, it is the day of the message. Any other day only when the sub-agent read it that way too (`suggested`), the clause has
    its verb before it, and the words don't rather date the noun: "about the talk on Friday", "a cake for the party on Friday"."""
    before = t[a:x[0]]
    joint = _JOINT.search(before)
    if _FIRM.search(before) or not joint or _BARE.fullmatch(joint[2]) or t[x[1]:].startswith("'s"):
        return False                                         # also "of last Friday" and "today's"
    if all(m[0] == "today" for m in x[2]):
        return True
    days = [m for m in x[2] if m.lastgroup in _DAY_KINDS and m.lastgroup != "weekend"]
    if not suggested or today is None or not days or not all((got := _date(m, today)) and got[0].isoformat() == suggested for m in days):
        return False
    if not _verb(t, a, a + joint.start()):
        return False                                         # "The meeting of the board on Friday was cancelled."
    ago = all(m.lastgroup in ("dayname", "ago") for m in days)
    return ago or joint[1] == "of" or joint[1] == "for" and not _READIES.search(before)


def _expressions(t, a, b, suggested="", today=None):
    """The statements of time in a clause that can date it: [(start, end, [match, ...])]. Neighbouring ones are one. One that a noun
    stands before counts only when no other does (`_joined`)."""
    out = []
    for m in _TOKENS.finditer(t, a, b):
        if out and re.fullmatch(r"[\s,]*(?:(?:at|on|in|the)\s+)?", t[out[-1][1]:m.start()]):
            out[-1] = (out[-1][0], m.end(), out[-1][2] + [m])
        else:
            out.append((m.start(), m.end(), [m]))
    return [x for x in out if not _ASIDE.search(t[a:x[0]])] or [x for x in out if _joined(t, a, x, suggested, today)]


def _verb(t, a, b, at=None):
    """"past", "present", "perfect" or "": the verb nearest before `at`, else the first one."""
    found = sorted([(m.start(), k) for k, r in (("past", _PAST), ("present", _PRESENT), ("perfect", _PERFECT))
                    for m in r.finditer(t, a, b)])
    found = sorted({**{p: _KINDS[k] for p, k in verbs_of.verbs(t, a, b) if k in _KINDS}, **dict(found)}.items())
    before = [k for p, k in found if at is None or p <= at]
    return (before[-1] if before and at is not None else found[0][1]) if found else ""


def _where(t, at):
    """(clause, clauses before it, the ones after it) for a position."""
    begin, end = _sentence(t, at)
    parts = _clauses(t, begin, end)
    n = next((i for i, (a, b) in enumerate(parts) if at < b), len(parts) - 1)
    return parts[n], parts[:n], parts[n + 1:]


def tense(text, at):
    """How the clause around a position speaks: "past", "present", "perfect" or "" when it has no verb."""
    t = _plain(text)
    own, before, _ = _where(t, at)
    for a, b in (own, *reversed(before)):
        found = _verb(t, a, b, at if (a, b) == own else None)
        if found:
            return found
    return ""


def _number(word):
    return int(word) if word.isdigit() else NUMBERS[word]


def _hhmm(hour, minute):
    whole = (hour * 60 + minute) % 1440
    return f"{whole // 60:02}:{whole % 60:02}"


def _clock(words, part=""):
    """(HH:MM or None, unclear): "8 am", "noon", "14:30", or a bare hour together with a part of the day."""
    if "noon" in words.split() or "midday" in words:
        return "12:00", False
    if "midnight" in words:
        return "00:00", False
    m = re.search(rf"({_PART_HOUR})?\b({_N})(?:[:.](\d\d))?(?: ?({_AP})\b)?", re.sub(rf"^{_QUALIFIER} ", "", words))
    h, minute, ap = _number(m[2]), int(m[3] or 0), m[4]
    if m[1]:
        minute = 30 if "half" in m[1] else 15 if "past" in m[1] else -15
    if h > 23 or minute > 59 or ap and not 1 <= h <= 12:
        return None, True
    if not ap and (h > 12 or m[2].startswith("0")):
        return _hhmm(h, minute), False
    if not ap and part:
        ap = "am" if part == "morning" or part == "night" and (h < 5 or h == 12) else "pm"
    if not ap:
        return None, True
    return _hhmm(h % 12 + (12 if ap == "pm" else 0), minute), False


def _date(m, today):
    """(day, last day or None, certain) for a match that names a day, or None when it can't be one."""
    words, kind = m[0], m.lastgroup
    if kind == "dayname":
        back = 2 if "before" in words else 1 if words in ("yesterday", "last night") else 0
        return today - timedelta(days=back), None, True
    if kind == "ago":
        n = words.split()[0]
        return today - timedelta(days=_number(n)), None, True
    if kind == "weekend":
        monday = today - timedelta(days=today.weekday() + 7)
        return (monday + timedelta(days=5) if "weekend" in words else monday), monday + timedelta(days=6), True
    if kind == "weekday":
        back = (today.weekday() - DAYS.index(words.split()[-1])) % 7
        return today - timedelta(days=back or 7), None, back != 0
    try:
        if kind == "iso":
            return date.fromisoformat(words.split()[-1]), None, True
        number, month = int(re.search(r"\b\d{1,2}(?!\d)", words)[0]), re.search(MONTH, words)[0][:3]
        year = re.search(r"\b\d{4}\b", words)
        found = date(int(year[0]) if year else today.year, MONTHS.index(month) + 1, number)
        return (found if year or found <= today else found.replace(year=found.year - 1)), None, True
    except ValueError:
        return None


_DAY_KINDS = ("dayname", "ago", "weekend", "weekday", "iso", "date")


def _part(matches):
    for m in matches:
        for p in PART_START:
            if re.search(rf"\b(?:{p}|to{p})\b", m[0]):
                return p
    return ""


def read(text, at, day, time, model_day=None, same_day=True):
    """The time the message gives for the feeling at position `at`, or None when it gives none that can be read. `day`
    and `time`: when the message was written, local. `model_day`: the full date a model read from it, already checked;
    `same_day`: the model takes the feeling to be of the day of the message."""
    t = _plain(text)
    own, before, after = _where(t, at)
    begin, end = _sentence(t, at)
    if _FUTURE.search(t, *own):
        return None
    found, verb = _expressions(t, *own), _verb(t, *own, at)
    if re.search(r"\b(?:made|left|got) me\b", t[own[0]:at]):   # "My train at 7 am made me nervous": the train's time
        found = [x for x in found if x[0] > at or not t[own[0]:x[0]].strip(" ,")]
    found = [x for x in found if not (x[0] > at and t[:x[0]].rstrip().endswith(",") and _SUBJECT.match(t[x[1]:own[1]]))]
    joined = before and t[:own[0]].endswith("and") and _SAME_SUBJECT.match(t, own[0])
    if not found and (not verb or joined):                   # "hopeless this morning and tired", "woke at 4 and felt sad"
        for clause in reversed(before):
            found = _expressions(t, *clause)[-1:]
            if found or _verb(t, *clause):
                break
    if not found and after and re.search(r"\band$", t[:after[0][0]]) and not _verb(t, *after[0]):
        found = _expressions(t, *after[0])[:1]               # "I felt sad and lonely at 8 am"
    if not found:
        return None
    x = min(found, key=lambda x: min(abs(x[0] - at), abs(x[1] - at)))
    matches, kinds = x[2], {m.lastgroup for m in x[2]}
    now = datetime.fromisoformat(f"{day}T{time}")
    dots = re.match(r"\s?m\.?", text[x[1]:], re.I) if re.search(r"\b[ap]\.$", text[x[0]:x[1]], re.I) else None    # "9 p.m."
    today, sayings = now.date(), text[x[0]:x[1] + (dots.end() if dots else 0)].strip(" ,")[:WORDS_CHARS]
    named = next((d for m in matches if m.lastgroup in _DAY_KINDS and (d := _date(m, today))), None)
    if _COARSE.search(t, begin, end) and not named:
        return None                                          # a habit or a longer period has no time of day
    since = bool(re.search(r"\bsince $", t[:x[0]])) or matches[0][0].startswith("since ")
    tense_now = verb or tense(text, at)
    if tense_now == "perfect" and since and named:
        return Stated(named[0].isoformat(), day if named[0] < today else None, None, f"since {sayings}"[:WORDS_CHARS])
    if tense_now == "present" or kinds == {"now"}:
        return Stated(day, None, time) if kinds & {"now"} or named and named[0] == today else None
    if kinds & {"hours"}:
        n = _number(next(m for m in matches if m.lastgroup == "hours")[0].split()[0])
        then = now - timedelta(hours=n)
        return Stated(then.date().isoformat(), None, then.strftime("%H:%M"), sayings)
    if not named:                                            # a time without a day: a day said just before, else the model's
        for clause in reversed(before):
            earlier = [m for _, _, ms in _expressions(t, *clause) for m in ms if m.lastgroup in _DAY_KINDS]
            named = next((d for m in reversed(earlier) if (d := _date(m, today))), None)
            if named:
                break
    if not named and model_day:
        named = (date.fromisoformat(model_day), None, True)
    if not named and (any(m[0].startswith("that ") for m in matches) or kinds == {"bare"} and re.search(r"\b(1[3-9]|2\d)$", matches[0][0])):
        return None                                          # "that evening"; "at 16" may be an age
    clear = kinds & {"span", "clock", "earlier"} or any(m[0].startswith(("in the", "all")) for m in matches)
    if not named and not same_day and not clear:
        return None                                          # "at 8": of a day nobody named
    start, last, sure = named or (today, None, True)
    if last:
        return Stated(start.isoformat(), last.isoformat(), None, sayings if len(matches) > 1 else "", sure)
    part, when, unclear = _part(matches), None, False
    clock = next((m for m in matches if m.lastgroup in ("span", "clock", "bare")), None)
    if clock is not None and clock.lastgroup == "span":
        ends = re.findall(rf"{_HOUR}(?: ?{_AP})?", re.sub(r"^(?:between|from) ", "", clock[0]))
        last_time = _clock(ends[-1])[0]
        ap = ends[-1][-2:]
        options = [o for o in (_clock(ends[0] if ends[0][-2:] in ("am", "pm") else f"{ends[0]} {p}")[0] for p in (ap, "am", "pm"))
                   if o and last_time and (o < last_time or last_time == "00:00")]
        when = options[0] if options else None
        unclear = when is None
    elif clock is not None:
        when, unclear = _clock(clock[0], part)
        if clock.lastgroup == "bare" and unclear and not named and not same_day:
            return None
        if unclear and start == today and re.search(rf"\b{_N}\b", clock[0]) and (
                time <= "12:00" or (_clock(f"{clock[0]} pm")[0] or "") > (now + timedelta(hours=1)).strftime("%H:%M") > time):
            morning = _clock(f"{clock[0]} am")[0]             # the evening is well ahead, so it can only be the morning
            when, unclear = (morning, False) if morning and morning <= time else (when, unclear)
        if "midnight" in clock[0] and any(m.lastgroup in _DAY_KINDS and m[0] != "today" for m in matches) \
                or when and when < PART_START["morning"] and any(m[0] == "last night" for m in matches):
            start += timedelta(days=1)                       # "yesterday around midnight", "last night at 2 am"
    begins = when or PART_START.get(part, "") if start == today else ""
    if begins and begins > time:                             # it would still be ahead
        if now.hour < 5 and not any(m.lastgroup in ("weekday", "iso", "date") for m in matches):
            start -= timedelta(days=1)                       # shortly after midnight "this evening" is the one before
        else:
            when, unclear = None, True
    if start > today:
        return None
    exact = when and re.match(r"(?:at (?!about|around))?(?=noon|midday|midnight|half |a quarter |quarter |\d|" + "|".join(w for w in NUMBERS if len(w) > 2) + ")", clock[0]) \
        and clock.lastgroup != "span"
    only_day = kinds <= set(_DAY_KINDS) and not part and "weekday" not in kinds
    return Stated(start.isoformat(), None, when, "" if exact or only_day else sayings, sure and not unclear)


def sort_time(time, words):
    """Where an entry stands within its day: its time, or the start of the part of the day it names, or ""."""
    return time or next((at for p, at in PART_START.items() if re.search(rf"\b(?:to)?{p}\b", (words or "").lower())), "")


def days_named(text, today):
    """The past days or weeks a message names, as [(first day, last day)] in ISO form: "yesterday", "on Saturday", "the 15th",
    "last week". Today itself isn't one of them: most messages are about it anyway."""
    t, found = _plain(text), []
    for m in _TOKENS.finditer(t):
        if m.lastgroup in _DAY_KINDS and m[0] not in ("today", "tonight") and not m[0].startswith("this "):
            got = _date(m, today)
            if got and got[0] < today:
                found.append((got[0].isoformat(), (got[1] or got[0]).isoformat()))
    for m in re.finditer(rf"\bthe (\d{{1,2}})(?:st|nd|rd|th)\b(?! (?:of )?{MONTH})", t):
        month = today if int(m[1]) <= today.day else today.replace(day=1) - timedelta(days=1)
        try:
            found.append((month.replace(day=int(m[1])).isoformat(),) * 2)
        except ValueError:
            continue
    return list(dict.fromkeys(found))
