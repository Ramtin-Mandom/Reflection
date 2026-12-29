"""What the user corrected, took back or said has changed. Pure functions with fixed rules, no model.

The sub-agent proposes that a new note corrects, takes back or replaces an earlier one (`session_extract.COMPARE_SYSTEM`). An
earlier note is only touched when the user's own words say so too, and when it is clear which note they mean:

- `read` looks for the wording: "Correction ...", "I got the month wrong", "in August, not in September", "I take that back".
- `rank` says which earlier notes it can concern. Where the user names what was wrong, only notes that hold that value qualify.
  Two that fit equally well leave the question open, and nothing is changed.
- `changes` works out what the corrected note says. It keeps what the user didn't correct, and it never takes the day of the
  correction for the day of the happening.

Anything that doesn't pass stays what it was: two notes that disagree, both kept.
"""
import re
from dataclasses import dataclass
from datetime import date

from app import clock, events, recall
from app.timefmt import MONTHS, WEEKDAYS

CORRECT, RETRACT = "correct", "retract"
CLEAR = 0.7                 # the next best note may fit at most this well, as a share of the best one

_VALUE = r"(?:dates?|days?|months?|years?|times?|weeks?|names?|numbers?|amounts?|sums?|prices?|ages?|places?|city|town|country|order|details?|person)"
_TOLD = r"(?:said|told|wrote|written|mentioned|noted|put|gave)"
# The user says outright that something they told is wrong.
_EXPLICIT = re.compile(
    r"(?:^|[.!?:\n]\s*)(?:(?:a|one|small|quick|just|and|oh|sorry|,)\s+){0,3}correction\b|\bcorrection for the record\b|"
    r"\b(?:let me|i (?:want|need|have) to|i'd like to|i should|i must) correct (?:myself|that|this|something|one thing|what|the|an?)\b|"
    rf"\bi (?:got|had) (?:the|that|his|her|their|its|a) (?:\w+ )?{_VALUE} (?:\w+ ){{0,4}}wrong\b|\bi (?:mixed up|confused) (?:the|his|her|their) (?:\w+ )?{_VALUE}\b|"
    r"\bi (?:got|had) (?:that|this|it) wrong\b|"
    rf"\bi {_TOLD}\b[^.!?]{{0,80}}\b(?:wrong(?:ly)?|incorrect(?:ly)?|by mistake|mistakenly|but (?:it|that) (?:was|is) (?:really|actually|in fact))\b|"
    rf"\bi (?:was|am) (?:wrong|mistaken) (?:when i {_TOLD}|about (?:the|that|his|her) (?:\w+ )?{_VALUE})\b|"
    r"\bi (?:misspoke|misremembered|meant to (?:say|write))\b|\bwhat i (?:said|told you|wrote)\b[^.!?]{0,60}\b(?:was|is) (?:wrong|not right|incorrect)\b", re.I)
_TAKEN_BACK = re.compile(
    r"\bi(?:'d like to| want to)? take (?:that|this|it|what i said)\b[^.!?]{0,40}\bback\b|\bi(?:'d like to| want to)? take back\b|"
    r"\b(?:take back|withdraw) (?:the|that|this|my) (?:\w+ ){0,2}(?:note|entry)\b|\btake (?:the|that|this|my) (?:note|entry)\b[^.!?]{0,80}\bback\b|"
    rf"\b(?:forget|ignore|disregard|scratch|scrap|strike|delete|remove) (?:that|this|what i (?:have |had )?{_TOLD})\b|"
    rf"\bwhat i {_TOLD}\b[^.!?]{{0,60}}\b(?:isn't|wasn't|is not|was not|never) (?:\w+ )?(?:true|happened)\b|"
    r"\bthat (?:isn't|wasn't|is not|was not|was never) (?:\w+ )?true\b|\bthat (?:never|didn't|did not) (?:\w+ )?happen(?:ed)?\b|"
    r"\bi made (?:that|this|it) up\b", re.I)
_CHANGED = re.compile(
    r"\b(?:no longer|any ?more|used to|now|nowadays|these days|since|left|quit|resign\w*|chang\w+|switch\w*|moved|stopp\w+|start\w*|"
    r"beg[au]n|became|become|end\w*|broke up|split up|gave up|given up|instead|new|by now|lately|meanwhile|returned|repaid|"
    r"(?:gave|given|got|gotten|brought|paid|sent|handed) (?:[\w']+ ){1,5}(?<!the )(?<!my )(?<!his )(?<!her )back|(?:gave|got|paid) back|paid off|sold|settled|not .{1,40} (?:yet|still))\b", re.I)
# "in August, not in September", "not Maria but Marta", "it wasn't 40, it was 60"
_CONTRAST = re.compile(r"(?:[,;:\u2013\u2014-]\s*|\band )(?:and )?not\b(?! only\b)|\b(?:rather than|instead of)\b", re.I)
_DENIES = re.compile(r"\b(?:not|wasn't|isn't|weren't|aren't|never)\b(?! only\b)", re.I)
_BUT = re.compile(r"^[^,;.!?]{1,40}(?:,? but\b|[,;.]\s*(?:it|that|this|he|she|they)(?: was|'s| is| were)\b)", re.I)
_TOLD_BUT = re.compile(rf"\bi (?:have |had )?{_TOLD}\b([^.!?]{{0,80}}?),? but (?:it|that|this|he|she|they)\b([^.!?]*)", re.I)
_STOPS = re.compile(r"[,;:.!?()\n\u2013\u2014]| - | but | it was | it is | who | because | when | that ", re.I)
_SMALL = {w: str(n) for w, n in events._NUMBER.items() if w != "one"}


def _plain(text):
    return (text or "").replace("\u2019", "'").replace("\u2018", "'")


def _kind(word):
    """(kind, value) of one word: month, weekday, number or other. "" for a word that carries nothing."""
    low = word.lower()
    digits = re.fullmatch(r"(\d+(?:[.,:]\d+)*)(?:st|nd|rd|th)?", low)
    if digits or low in _SMALL:
        return "number", digits[1] if digits else _SMALL[low]
    for names, kind, short in ((MONTHS, "month", 3), (WEEKDAYS, "weekday", 3)):
        for name in names:
            if low[:short] == name.lower()[:short] and (low == name.lower() or low in _FULL[kind]):
                return kind, name.lower()[:3]
    if len(low) < 3 or low in recall._COMMON:
        return "", ""
    return "word", recall._stem(low)


_FULL = {"month": frozenset("january february march april may june july august september october november december sept jan feb mar apr jun jul "
                            "aug sep oct nov dec".split()),
         "weekday": frozenset("monday tuesday wednesday thursday friday saturday sunday".split())}


def _tokens(text):
    """[(start, end, word, kind, value)] of the words that can be a value."""
    out = []
    for m in re.finditer(r"\d+(?:[.,:]\d+)*(?:st|nd|rd|th)?\b|[^\W\d_]+(?:'[^\W\d_]+)?", _plain(text)):
        kind, value = _kind(m[0].split("'")[0])
        if kind:
            out.append((*m.span(), m[0], kind, value))
    return out


def _values(text):
    return {t[3:] for t in _tokens(text)}


def _of_date(value):
    """What a date can be called: ("month", "sep"), ("number", "2026"), its weekday and the number of its day."""
    parts = (value or "").split("-")
    out = {("number", parts[0])} if parts[0] else set()
    if len(parts) > 1:
        out.add(("month", MONTHS[int(parts[1]) - 1].lower()[:3]))
    if len(parts) > 2:
        out |= {("number", str(int(parts[2]))), ("weekday", WEEKDAYS[date.fromisoformat(value).weekday()].lower()[:3])}
    return out


@dataclass(frozen=True)
class Mend:
    """What a message says about something told before."""
    kind: str                       # CORRECT or RETRACT
    explicit: bool                  # said outright; otherwise only a contrast ("X, not Y")
    wrong: frozenset = frozenset()  # the values the user calls wrong
    right: tuple = ()               # the value in their place, of the same kind, when the words give exactly one
    said: str = ""                  # the user's words


def _span(text, start, end):
    """The sentences a quote stands in, and the one before."""
    marks = [m.end() for m in re.finditer(r"[.!?]+(?=\s|$)|\n", text)]
    begin = max((m for m in marks if m <= start), default=0)
    stop = min((m for m in marks if m >= end), default=len(text))
    before = max((m for m in marks if m < begin), default=0)
    return text[before:begin].strip(), text[begin:stop].strip()


def _wrong(text):
    """(the values called wrong, the value given instead). A word that is said of both is neither."""
    text = _plain(text)
    m = _TOLD_BUT.search(text)
    if m:                                                   # "I said 900, but it is 950"
        before, after = ([t for t in _tokens(text) if m.start(i) <= t[0] < m.end(i)] for i in (1, 2))
        pairs = [(a, b) for a in before for b in after if a[3] == b[3] != "word" and a[4] != b[4]]
        if len(pairs) == 1:
            return frozenset({pairs[0][0][3:]}), (pairs[0][0][4], pairs[0][1][2])
    m = _CONTRAST.search(text)
    if m is None:
        m = next((d for d in _DENIES.finditer(text) if _BUT.search(text[d.end():])), None)
    if m is None:
        return frozenset(), ()
    rest = text[m.end():]
    cut = _STOPS.search(rest.lstrip())
    stop = m.end() + (len(rest) - len(rest.lstrip()) + cut.start() if cut else len(rest))
    inside = [t for t in _tokens(text) if m.end() <= t[0] < stop][:4]
    outside = [t for t in _tokens(text) if not m.end() <= t[0] < stop]
    said = {t[3:] for t in outside}
    wrong = [t for t in inside if t[3:] not in said]
    right = ()
    if len(wrong) == 1:
        named = wrong[0][3] == "word" and wrong[0][2][:1].isupper()
        same = [t for t in outside if t[3] == wrong[0][3] and (not named or t[2][:1].isupper() and t[0])]
        if wrong[0][3] == "word" and not named:
            same = []                                       # which word stands for which can't be told
        near = [t for t in same if t[1] <= m.start()][-1:] or same[:1]
        if near and (len({t[4] for t in same}) == 1 or wrong[0][3] == "number"):
            right = (wrong[0][4], near[0][2])
    return frozenset(t[3:] for t in wrong), right


def read(text, start=0, end=None):
    """The `Mend` in the user's words around a quote, or None. The sentence before counts when it only announces the
    correction ("I got the month wrong. It was August."), not when it already is one about something else."""
    before, own = _span(text, start, len(text) if end is None else end)
    if own.endswith("?"):
        return None
    wrong, right = _wrong(own)
    announced = bool(before) and not before.endswith("?") and not _wrong(before)[0]
    said = f"{before} {own}" if announced and (_EXPLICIT.search(_plain(before)) or _TAKEN_BACK.search(_plain(before))) else own
    plain = _plain(said)
    if _EXPLICIT.search(plain):
        return Mend(CORRECT, True, wrong, right, said)
    if _TAKEN_BACK.search(plain):
        return Mend(CORRECT if wrong else RETRACT, True, wrong, right, said)
    return Mend(CORRECT, False, wrong, right, said) if wrong else None


def changed(text, start=0, end=None):
    """Whether the words around a quote say that something is different now."""
    return bool(_CHANGED.search(_plain(_span(text, start, len(text) if end is None else end)[1])))


# ---------------------------------------------------------------- which note is meant

def _topic(text):
    return events.concepts(text) | {n[:6] for n in events._names(text)}


def _also(text):
    """Words that name no topic and still tell two notes apart: "I started there", "I left there"."""
    return set(re.findall(r"[^\W\d_]{4,}", _plain(text).lower())) - {n.lower() for n in (*MONTHS, *WEEKDAYS)} - _FULL["month"]


def rank(new, existing):
    """Earlier notes a correction can concern, best first: [(note, points)]. `new` has "mend"."""
    mend, out = new["mend"], []
    topic = _topic(new["text"]) - {v for _, v in mend.wrong}
    for e in existing:
        if e["status"] not in ("confirmed", "tentative") or not set(e["context_ids"]) & set(new["context_ids"]):
            continue
        if mend.wrong and not mend.wrong & (_values(e["text"]) | _of_date(e["event_date"])):
            continue
        shared = topic & _topic(e["text"])
        if shared:
            out.append((e, len(shared) + len(_also(new["text"]) & _also(e["text"])) / 2))
    return sorted(out, key=lambda x: -x[1])


def meant(ranked):
    """The IDs of the notes that fit about equally well. One: that is the note."""
    return [e["id"] for e, points in ranked if points > CLEAR * ranked[0][1]]


# ---------------------------------------------------------------- what it says then

def _replace(text, mend):
    """The text with the wrong value replaced, or None when that can't be done word for word."""
    if not mend.right:
        return None
    value, word = mend.right
    places = [t for t in _tokens(text) if t[4] == value]
    if len(places) != 1:
        return None
    return text[:places[0][0]] + word + text[places[0][1]:]


def _date(old, new, mend):
    """The date after the correction. The day on which the user corrects something is not when it happened."""
    was, given = old["event_date"] or "", new["date"] or ""
    if given and _of_date(given) & {t[3:] for t in _tokens(mend.said)} and not mend.wrong & _of_date(given):
        return given
    if not mend.wrong & _of_date(was):
        return was                                          # it isn't about the date
    month = [n for n, m in enumerate(MONTHS, start=1) if mend.right and _kind(mend.right[1]) == ("month", m.lower()[:3])]
    if month and f"{was[:4]}-{month[0]:02d}" <= clock.today().isoformat()[:7]:
        return f"{was[:4]}-{month[0]:02d}"
    precise = mend.wrong & _of_date(was) & (_of_date(was) - _of_date(was[:7]))
    return was[:7] if precise == mend.wrong & _of_date(was) else ""


def changes(old, new):
    """{"text", "date"} of the corrected note, or None when the user's words don't give it. What the old note says beyond
    what was corrected stays: then only the wrong value is replaced, or only the date."""
    mend, own = new["mend"], new["origin"] == "user_statement"
    day = _date(old, new, mend)
    wrong = {v for _, v in mend.wrong}
    lost = {w for w in _topic(old["text"]) - _topic(new["text"]) if not w.startswith(tuple(wrong) or "?")}
    mended = _replace(old["text"], mend)
    in_text = bool(mend.wrong & _values(old["text"]))
    if lost and mended:
        text = mended
    elif lost and mend.wrong and not in_text:
        text = old["text"]                                  # only its date was wrong
    elif own:
        text = new["text"]
    else:
        text = mended or (old["text"] if mend.wrong and not in_text else None)
    return None if text is None else {"text": text, "date": day}


def title(old_title, new):
    """The title of a theme that repeats the wrong value, corrected. Any other title stays."""
    if not new["mend"].wrong & _values(old_title):
        return old_title
    return _replace(old_title, new["mend"]) or new["title"]
