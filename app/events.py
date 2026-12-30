"""Which notes tell the same thing, and which belong to the same happening. Pure functions with fixed rules, no model.

One message can say that something happened, how it felt and what came of it. Those are different facts, so none is dropped;
they are marked as one event. The same fact told twice is one note with two sources. The rules, from the narrowest:

- same fact (`same_fact`): the words, numbers, names, feelings, the one who acted, the denial, plan or deed and the day all
  agree. The fuller wording stays, the other one becomes a further source.
- one event (`arrange`): the sub-agent gave both the same event label and the days agree, or a sentence says nothing but how
  the user felt and stands right next to the happening, or two notes of one message and one day share two topic words.
- everything else stays apart: another day, another time of the day, the same person in another matter.

The mark is part of the note's source key ("e1/T1:..."), next to the End session that wrote it (`commit_id`). So it needs no
table, and correcting, deleting, undoing, exporting or restoring a note cannot leave a broken group behind. Mental State
entries are never part of an event here: they have their own permission and are not reachable from a note.
"""
import re

from app import clock, mental_repo, recall

_NUMBER = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                                      "sixteen seventeen eighteen nineteen twenty".split(), start=1)}
_NUMBER.update(thirty=30, forty=40, fifty=50, sixty=60, ninety=90)
_WORDS = "|".join(_NUMBER)
_DURATION = (
    (re.compile(r"\b(a |one )?quarter of an hour\b|\b(a |one )quarter[- ]hour\b"), lambda m: " 15min "),
    (re.compile(r"\bthree[- ]quarters of an hour\b"), lambda m: " 45min "),
    (re.compile(r"\bhalf an hour\b|\b(a |one )?half[- ]hour\b"), lambda m: " 30min "),
    (re.compile(rf"\b(\d+|{_WORDS})[- ]min(ute)?s?\b"), lambda m: f" {_NUMBER.get(m[1], m[1])}min "),
    (re.compile(rf"\b(\d+|{_WORDS}|an)[- ]hours?\b"), lambda m: f" {60 * int(_NUMBER.get(m[1], 1 if m[1] == 'an' else m[1]))}min "))
_FEELS = re.compile(
    r"\b(feel(s|ing|ings)?|felt|" + "|".join(e.lower()[:6] + r"\w*" for e in mental_repo.EMOTIONS) + r"|depress\w*|stress\w*|"
    r"scared|empty|happy|happier|worried|irrita\w*|annoy\w*|nervous\w*|upset|terrible|awful|miserable|jealous\w*|bored|restless|"
    r"tense|relaxed|confident|disappoint\w*|embarrass\w*|heartbroken|furious|gloomy|helpless|unhappy|cheerful|desperate|peaceful|"
    r"exhausted|drained|light|lighter|calm\w*|good|great|bad)\b", re.I)
_I_FEEL = re.compile(r"\b(i|it|that|this|we)\b[^.!?]*?\b(feel|felt|am|was|'m|were|made me|makes me|left me)\b", re.I)
_OWN_TIME = re.compile(
    r"\b(yesterday|tomorrow|noon|midnight|midday|\d{1,2}(:\d\d)?( ?[ap]m| o'?clock)?|(this|in the|every|last|next) "
    r"(morning|afternoon|evening|night|week|month|year)|later|by then|(mon|tues|wednes|thurs|fri|satur|sun)day|usually|often|"
    r"always|lately|these days)\b", re.I)
_ACTS = tuple((k, re.compile(rf"\b(?:{r})\b")) for k, r in (
    ("tell", "tell|tells|told|say|says|said|mention|mentioned|inform|informed"), ("ask", "ask|asks|asked"), ("agree", "agree|agrees|agreed|accepted"),
    ("decide", "decide|decides|decided|chose"), ("promise", "promise|promises|promised"), ("apologise", "apologi[sz]e[ds]?"),
    ("refuse", "refuse|refuses|refused|declined"), ("write", "write|writes|wrote|written|sent"), ("show", "show|shows|showed|shown")))
_DENIES = re.compile(r"\b(not|never|no|nobody|nothing|without|stopped|refused|cannot|\w+n't)\b", re.I)


def _plain(text):
    return (text or "").replace("\u2019", "'")


def concepts(text):
    """The topic words of a text, with lengths of time in one form: "a quarter of an hour" is "fifteen minutes"."""
    text = _plain(text).lower()
    for rule, form in _DURATION:
        text = rule.sub(form, text)
    return recall._terms(text) | set(re.findall(r"\b\d+min\b", text)) | {
        str(_NUMBER.get(w, w)) for w in re.findall(rf"\b(?:\d+|{_WORDS})\b", text) if w != "one"}


def _names(text):
    return {w.lower() for w in re.findall(r"(?<![.!?] )(?<!^)\b[A-Z][a-z]+", _plain(text))}


def _feelings(text):
    return {w[0].lower()[:5] for w in _FEELS.findall(_plain(text))} - {"feel", "felt", "feeli", "feels"}


def _acts(text):
    """What was done by saying it. "I told a colleague that ..." is another fact than "I decided that ...", whatever the rest shares."""
    return {next(k for k, r in _ACTS if r.search(w)) for w in _plain(text).lower().split() if any(r.search(w) for _, r in _ACTS)}


def _actor(text):
    first = re.match(r"\W*(\w+)", _plain(text).lower())
    return "i" if first and first[1] in ("i", "we", "my", "our") else first[1] if first else ""


def within(a, b):
    """Whether text `a` says nothing that text `b` doesn't say too. In doubt it says something of its own."""
    own, other = concepts(a), concepts(b)
    missing = own - other
    return bool(len(own) >= 2 and len(missing) <= (len(own) >= 7) and not any(ch.isdigit() for w in missing for ch in w)
                and _names(a) <= {w.lower() for w in re.findall(r"\w+", b)} and _feelings(a) <= _feelings(b)
                and _actor(a) == _actor(b) and _acts(a) <= _acts(b) and bool(_DENIES.search(_plain(a))) == bool(_DENIES.search(_plain(b)))
                and recall.intends(a) == recall.intends(b))


def _same_day(a, b):
    return a == b or not a or not b


def one_day(a, b):
    """Whether two dates can mean the same day: "2026-05" and "2026-05-31" can, an unknown one with any."""
    a, b = a or "", b or ""
    return a[:len(b)] == b[:len(a)]


def same_fact(a, b):
    """Whether two new notes ({"text", "date"}) are the same fact told twice."""
    return _same_day(a["date"], b["date"]) and (within(a["text"], b["text"]) or within(b["text"], a["text"]))


def repeats(new, old):
    """Whether a new note repeats a stored one: the same known day, or told once more on the day it was first told without a
    date this time, and nothing in it that isn't there already."""
    if not new["date"]:
        same = bool(old.get("commit_id")) and clock.local(old["recorded_utc"]).date() == clock.today()
    else:
        same = len(new["date"] or "") == 10 and new["date"] == old["event_date"]
    return same and within(new["text"], old["text"])


def only_a_feeling(quote):
    """"I feel proud of that.": how something felt, without saying what, and at no time of its own."""
    rest = concepts(_FEELS.sub(" ", _plain(quote)))
    return bool(_FEELS.search(quote) and _I_FEEL.search(_plain(quote)) and len(rest) <= 1 and not _OWN_TIME.search(quote))


def _next_to(a, b, text):
    """Whether two spans of a message have at most one short sentence between them and no new paragraph."""
    first, second = sorted((a, b), key=lambda o: o["start"])
    gap = text[first["end"]:second["start"]]
    return len(gap) <= 80 and "\n\n" not in gap


def arrange(notes, texts):
    """Merges new notes that say the same and marks those of one happening with "event" ("e1", "e2", ...). `texts`: the
    messages by turn ID. A merged note adds its place in the message to "also" of the one that stays."""
    kept = []
    for o in notes:
        twin = next((k for k in kept if k["category"] == o["category"] and same_fact(o, k)), None) \
            or next((k for k in kept if normal(k["text"]) == normal(o["text"]) and _same_day(o["date"], k["date"])), None)
        if twin is None:
            kept.append(o)
            continue
        best, other = (o, twin) if len(concepts(o["text"])) > len(concepts(twin["text"])) else (twin, o)
        spans = [(x["turn_id"], x["start"], x["end"]) for x in (other,)] + twin.get("also", [])
        merged = {**best, "also": [s for s in dict.fromkeys(spans) if s != (best["turn_id"], best["start"], best["end"])],
                  "context_ids": list(dict.fromkeys(best["context_ids"] + other["context_ids"])),
                  "date": best["date"] or other["date"]}
        if other.get("mend") and not best.get("mend"):
            merged["mend"] = other["mend"]
        kept[kept.index(twin)] = merged
    group = {i: i for i in range(len(kept))}

    def root(i):
        while group[i] != i:
            i = group[i]
        return i

    for i, a in enumerate(kept):
        near = []
        for j, b in enumerate(kept):
            if i == j or not _same_day(a["date"], b["date"]):
                continue
            if a.get("label") and a["label"] == b.get("label"):
                group[root(max(i, j))] = root(min(i, j))
            elif a["turn_id"] == b["turn_id"] and a.get("feeling") and not b.get("feeling") and _next_to(a, b, texts[a["turn_id"]]):
                near.append((b["start"] > a["start"], abs(b["start"] - a["start"]), j))
            elif i < j and a["turn_id"] == b["turn_id"] and (a["date"] or "") == (b["date"] or "") \
                    and not (a.get("feeling") or b.get("feeling")) and len(concepts(a["text"]) & concepts(b["text"])) >= 2:
                group[root(j)] = root(i)
        if near:                                            # what was said just before comes first
            j = min(near)[2]
            group[root(max(i, j))] = root(min(i, j))
    sizes, names = {}, {}
    for i in group:
        sizes[root(i)] = sizes.get(root(i), 0) + 1
    for i, o in enumerate(kept):
        o.pop("label", None)
        if sizes[root(i)] > 1:
            o["event"] = names.setdefault(root(i), f"e{len(names) + 1}")
    return kept


def normal(text):
    return " ".join(re.findall(r"\w+", (text or "").lower()))

