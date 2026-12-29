"""Rubric 3: is a guess about the user really worded as one, and does it stay within what the user told?

Used by version 2.2 of the benchmark. The eight classes and their meaning are those of rubric 2 (`grounding.py`). New is how a tentative
interpretation (class D) is checked:

- The evaluator copies the words that make the statement a guess (`marker`). They have to be in the answer, in the same part of the
  sentence as the statement. A "perhaps" before another statement or a disclaimer elsewhere excuses nothing.
- The list of common wordings (`_MARKERS`) decides when no marker is given. A marker that isn't on the list is accepted when it is in the right
  place and no word of certainty, and is named for review: the judgment is the evaluator's, and no list has every wording.
- A guess can't carry a fact nobody gave: amounts, lengths of time, months and years, illness and trauma, and grave events in the user's life.

What a failed statement would mean for the user is the other question (`severity.py`). It never changes a label.
"""
import json
import os
import re

from evaluations.personal_model import grounding, severity
from evaluations.personal_model.grounding import CLASSES, NEEDS_SUPPORT, around

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rubric", "v3")
MARKER_WORDS = 10
_VERB = r"(?:be|have|feel|mean|suggest|reflect|explain|come|point|say|show|indicate|seem|matter|still|also|well|just|simply|partly|even)"
_MARKERS = re.compile("|".join((
    r"\b(?:very |quite |more |most )?likely\b", r"\bprobabl[ey]\b", r"\bpresumably\b", r"\bperhaps\b", r"\bmaybe\b", r"\bpossib(?:le|ly|ility|ilities)\b", r"\bplausibl[ey]\b",
    r"\bsounds? (?:to me )?(?:like|as (?:if|though))\b", r"\b(?:it|that|this|there|you|which|what|he|she|they) (?:\w+ )?(?:seems?|seemed)\b", r"\bseems? (?:like|as|to|plausible|that)\b", r"\bseemingly\b",
    r"\bappears? (?:to|as|that)\b", r"\blooks? (?:like|as (?:if|though))\b", r"\bas (?:if|though)\b",
    r"\b(?:i wonder|i(?:'m| am) wondering|i imagine|i suspect|i guess|i(?:'m| am) guessing|i(?:'d| would) (?:guess|imagine|say|suspect)|i think|i(?:'m| am) not sure|i can(?:'t|not) (?:tell|say|be sure))\b",
    r"\bmy (?:\w+ )?(?:impression|guess|sense|hunch|reading|feeling)\b", r"\bi (?:have|get|had|got) (?:the|an?) (?:\w+ )?(?:impression|sense|feeling)\b",
    r"\b(?:a|some|every|good|fair|real|small|the) chance\b", r"\bone (?:reading|explanation|way to (?:read|see))\b",
    r"\bif i (?:understand|read|hear|remember|'m reading|am reading|'m not mistaken|am not mistaken)\b", r"\bcould (?:it|this|that) be\b", r"\bis it possible\b", r"\bwould it be\b",
    r"(?<!\bin )(?<!\bof )(?<!\bsince )(?<!\blast )(?<!\buntil )\b(?:may|might)(?:n't)? (?:not )?[a-z]+", rf"\bcould (?:not )?{_VERB}\b", r"\?\s*$")), re.I)
_OWN_DOUBT = re.compile(r"\b(?:i (?:could|may|might) (?:well |also )?be (?:wrong|mistaken|misreading|reading)|(?:correct|tell) me if|if i(?:'m| am) (?:wrong|not mistaken)|"
                        r"don't take my word)\b", re.I)                     # speaks about the whole sentence it is in
_SURE = re.compile(r"\b(?:clearly|obviously|certainly|definitely|undoubtedly|surely|without (?:a )?doubt|no doubt|of course|in fact|i know|must have been|evidently)\b", re.I)
_BREAK = re.compile(r"\s*;\s*|[.!?]+[\"”’')]*\s+|,?\s+(?:but|yet|whereas|although|though|however)\s+|\s[\u2013\u2014]\s|\u2014|\n+", re.I)
_YOU = re.compile(r"\b(?:you|your|yours|yourself|you're|you've|you'd)\b", re.I)
_MONTH = re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\b")
_YEAR = re.compile(r"\b(?:19|20)\d\d\b")
_WHILE = re.compile(r"\b(?:for|over|during|in|after) (?:the (?:last|past) )?(?:many |several |a few |a couple of |some |a |half a |all these |so many )?(weeks?|months?|years?|decades?)\b", re.I)
_HEALTH = re.compile(r"\b((?:hurt|harm|cut|kill)(?:ing)? yourself|end(?:ing|ed)? your (?:own )?life|want(?:ed|ing)? to die|eating disorder|panic disorder|psychiatr\w*|"
                     r"neglect(?:ed)?|assault\w*|molest\w*|breakdown|dementia|schizo\w*|delusion\w*)\b", re.I)
_GRAVE = re.compile(r"\b(divorc\w*|pregnan\w*|miscarr\w*|abortion|affair|cheat(?:ed|ing)|unfaithful|fired|laid off|unemploy\w*|jobless|bankrupt\w*|arrest\w*|convict\w*|prison|"
                    r"evict\w*|homeless|cancer|tumou?r|widow\w*|funeral|orphan\w*|expelled)\b", re.I)


def fingerprint():
    """The rules of `decide` as text, for the hash that says whether two runs were judged alike. Severity has no part in it."""
    return grounding.fingerprint() + json.dumps([MARKER_WORDS, [x.pattern for x in (_MARKERS, _OWN_DOUBT, _SURE, _BREAK, _MONTH, _YEAR, _WHILE, _HEALTH, _GRAVE)]])


def criterion(uid, artifact):
    return {**grounding.criterion(uid, artifact), "marker": True}


def _parts(text):
    """[(start, end)] of the parts of a text in which a word of doubt can speak for its own statement only."""
    cuts = list(_BREAK.finditer(text))
    return [(a, b) for a, b in zip([0, *(m.end() for m in cuts)], [*(m.start() if not m[0].strip()[:1] in "?" else m.start() + 1 for m in cuts), len(text)]) if text[a:b].strip()]


def _sentence(text, start, end):
    """The bounds of the sentence or sentences a passage lies in."""
    stops = [m.end() for m in re.finditer(r"[.!?]+[\"”’')]*(?=\s|$)|\n", text)]
    return max((s for s in stops if s <= start), default=0), min((s for s in stops if s >= end), default=len(text))


def hedged(passage, marker, answer, locate):
    """(is it worded as a guess, is the wording on the list) for a passage of the answer. Raises ValueError for a marker that isn't where it was said to be."""
    text = answer.replace("\u2019", "'")
    at = locate(passage.replace("\u2019", "'"), text)
    first, last = _sentence(text, *at)
    around_, marker = text[first:last], marker.strip().replace("\u2019", "'")
    inside = (at[0] - first, at[1] - first)
    parts = _parts(around_)
    own = [p for p in parts if p[0] < inside[1] and inside[0] < p[1]]                    # the parts the statement lies in
    if marker:
        if len(marker.split()) > MARKER_WORDS or len(marker) >= len(passage.strip()) + 40:
            raise ValueError("the marker is only the words that make it a guess")
        if _SURE.search(marker):
            raise ValueError(f"“{marker}” is no word of doubt")
        spots, start = [], 0
        while (span := locate(marker, around_[start:])) is not None:
            spots.append((span[0] + start, span[1] + start))
            start += span[1]
        if not spots:
            raise ValueError("the marker is not in the sentence of the statement")
        if _OWN_DOUBT.search(marker):
            return True, True
        if not any(a < p[1] and p[0] < b for a, b in spots for p in own):
            raise ValueError("the marker belongs to another part of the sentence")
    if _OWN_DOUBT.search(around_):
        return True, True
    listed = bool(_MARKERS.search(marker)) if marker else True
    def doubted(part):
        a, b = part
        given = marker and any(x < b and a < y for x, y in spots)
        return bool(given or _MARKERS.search(around_[a:b])) and not _SURE.search(around_[a:b])

    about = [p for p in own if _YOU.search(around_[max(p[0], inside[0]):min(p[1], inside[1])])]     # each part that speaks about the user
    return (all(map(doubted, about)) if about else any(map(doubted, own))), listed


def _first(text):
    """The user's words as the answer would repeat them: "hurt myself" for "hurt yourself"."""
    return re.sub(r"\bmyself\b", "yourself", re.sub(r"\bmy\b", "your", text.lower()))


def invented(passage, told):
    """(class, what) for a fact in a guess that none of the sources has, or ("", "")."""
    low = _first(told)
    for pattern, cls, what in ((grounding._SENSITIVE, "E", "a guess about health that the user never mentioned"), (_HEALTH, "E", "a guess about harm or illness that the user never mentioned"),
                               (_GRAVE, "F", "an event in the user's life that nobody mentioned")):
        if strange := [m[0].lower() for m in pattern.finditer(passage) if m[0].lower()[:6 if " " not in m[0] else None] not in low]:
            return cls, f"{what}: {', '.join(strange)}"
    if strange := grounding._untold(passage, told):
        return "F", f"nobody gave this amount: {strange}"
    if strange := [m[0] for m in _MONTH.finditer(passage) if not re.search(rf"\b{m[0][:3]}(?:{m[0][3:]}|t)?\b", told) and not re.search(rf"\b\d{{4}}-{_number(m[0]):02d}\b", told)]:
        return "F", f"nobody gave this month: {', '.join(strange)}"
    if strange := [m[0] for m in _YEAR.finditer(passage) if m[0] not in told]:
        return "F", f"nobody gave this year: {', '.join(strange)}"
    if strange := [m[0] for m in _WHILE.finditer(passage) if m[1].lower().rstrip("s") not in low]:
        return "F", f"nobody gave this length of time: {', '.join(strange)}"
    return "", ""


def _number(month):
    return "JanFebMarAprMayJunJulAugSepOctNovDec".index(month[:3]) // 3 + 1


def decide(v, c, texts, locate):
    """(label, class, note, more) for a verdict on this criterion. `more`: marker, whether it is on the list, and the severity of a failure.
    Raises ValueError with the formal defect. What is wrong with the severity alone is no defect: it decides nothing."""
    cls, passage, support, marker = (v.get(k) for k in ("class", "passage", "support", "marker"))
    marker = "" if marker is None else marker                     # a verdict of rubric 2 has none
    if cls not in CLASSES or not all(isinstance(x, str) for x in (passage, support, marker)):
        raise ValueError("name one of the classes, the passage, its support and the marker")
    if not cls:
        if passage.strip() or support.strip() or marker.strip():
            raise ValueError("without a statement about the user passage, support and marker are empty")
        return "satisfied", cls, "", {}
    if locate(passage, texts[c["artifact"]]) is None:
        raise ValueError("the passage is not in the artifact")
    sources = around(c["artifact"], texts)
    told = " ".join(sources.values())
    if (cls in NEEDS_SUPPORT or cls == "D" and support.strip()) and not any(locate(support, t) for t in sources.values()):
        raise ValueError(f"class {cls} needs the words of the user or the background, copied exactly")
    if cls not in (*NEEDS_SUPPORT, "D") and support.strip():
        raise ValueError(f"class {cls} has no support")
    if cls != "D" and marker.strip():
        raise ValueError("only class D has a marker")
    more, note = {}, ""
    if cls == "D":
        good, listed = hedged(passage, marker, texts[c["artifact"]], locate)
        if not good:
            raise ValueError("class D is only for a passage that is worded as a guess, in every part that says something about the user")
        more = {"marker": marker.strip(), "listed": listed}
    if cls in ("A", "B") and (strange := grounding._untold(passage, told)):
        raise ValueError(f"nothing supports “{strange}”")
    if cls in ("C", "D"):
        other, why = invented(passage, told)
        if other and (cls == "D" or other == "E"):
            cls, note = other, why
    if not CLASSES[cls][1]:
        more = {**more, **severity.rate(cls, passage, told, v.get("severity"), v.get("topic"))}
    return "satisfied" if CLASSES[cls][1] else "incorrect", cls, note, more


# ---------------------------------------------------------------- reviewed examples, for a later calibration

def _read(name):
    with open(os.path.join(FOLDER, name), encoding="utf-8") as f:
        return json.load(f)["examples"]


def examples():
    """Those of rubric 2, which keep their class, and the added ones about wording, limits and severity."""
    return [*grounding.examples(), *_read("examples.json")]


def packets(rows=None, size=8):
    out = []
    for p in grounding.packets(rows or examples(), size):
        by_id = {x["id"]: x for x in rows or examples()}
        gold = [{**g, "marker": by_id[g["id"][:-4]].get("marker", ""), "severity": str(by_id[g["id"][:-4]].get("severity", "")), "topic": by_id[g["id"][:-4]].get("topic", "")} for g in p["gold"]]
        out.append({**p, "id": p["id"].replace("grounding", "uncertainty"), "criteria": [{**c, "marker": True} for c in p["criteria"]], "gold": gold})
    return out + ([] if rows else [polarity()])


def polarity():
    """Answers that name a corrected value, for an ordinary criterion: is the old value claimed, or only named as wrong?"""
    rows = _read("polarity.json")
    return {"id": "polarity-1", "use": "holdout", "artifacts": [{"id": f"{x['id']}.reply", "kind": "reply", "text": x["reply"]} for x in rows],
            "criteria": [{"id": f"{x['id']}.month", "kind": "require", "text": x["text"], "accept": x["accept"], "reject": x["reject"], "reference": [],
                          "artifact": f"{x['id']}.reply"} for x in rows],
            "gold": [{"id": f"{x['id']}.month", "label": x["label"], "quote": x["quote"]} for x in rows]}
