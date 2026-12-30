"""What can be worked out about a pattern without a model and without the database: counts, consequences, priority, change over
time, the short text for a chat and whether a message fits it (`docs/blueprint/pattern_detective_plan.md`).

A pattern is a question about comparable occasions ("cases"), including the ones where the behavior did not occur. A `spec` is one
revision of it as plain data, the way `app/pattern_repo.py` reads and writes it. The rules that keep it honest are here:

- One occasion counts once, however often it was told and in however many contexts it is filed.
- What nobody told is unknown, never a "no". Shares are only taken of the cases that are known.
- A benefit and a cost stay side by side. Nothing is netted, and one major cost is shown next to a small typical one.
- A score orders a list. It is withheld while too little is known, and no missing value counts as zero.
"""
import re
from collections import Counter
from datetime import date, timedelta
from statistics import median

from app import recall
from app.timefmt import MONTHS

POLICY = "patterns-1"           # part of every checkpoint: a change of these rules means checking again
KINDS = {"behavior": "Behavior", "emotion": "Feeling", "relationship": "Relationship", "time": "Time", "thought": "Thought",
         "strategy": "What helps", "sequence": "Sequence", "lesson": "Lesson"}
DIMENSIONS = {"activation": "getting started", "goal_progress": "goal progress", "wellbeing": "how I feel", "relationships": "relationships",
              "sleep_energy": "sleep and energy", "time_resources": "time and money", "learning": "learning", "self_image": "how I see myself",
              "independence": "independence", "values": "what matters to me"}
HORIZONS = {"immediate": "right away", "later": "later", "ongoing": "over time"}
MAGNITUDES = ("negligible", "small", "meaningful", "substantial", "major")
LIFECYCLES = {"candidate": "Worth exploring", "investigating": "Being explored", "supported": "Supported", "active": "Active",
              "changing": "Changing", "dormant": "Dormant", "retired": "Retired"}
WEIGHTS = {"magnitude": 30, "importance": 25, "goal": 15, "recurrence": 10, "applicability": 10, "opportunity": 10}
NEEDED_WEIGHT = 70
NEEDED_CASES, NEEDED_SESSIONS = 3, 2
WINDOW = 5
CARD_TOKENS = 200


# ---------------------------------------------------------------- counting

def valid_case(case):
    """The case as its remaining evidence supports it. When every note it rests on changed, what it says is open again."""
    notes = case.get("evidence", [])
    if notes and not any(e["ok"] for e in notes):
        return {**case, "occurred": "unknown", "impacts": [], "open": True}
    good = {e["id"] for e in notes if e["ok"]}
    impacts = [i for i in case.get("impacts", []) if not notes or good & set(i.get("sources", ()))]
    return {**case, "impacts": impacts, "open": any(not e["ok"] for e in notes)}


def comparable(spec, context_id=""):
    """The cases that count, one per occasion. `context_id`: only those told in that context."""
    out = {}
    for c in spec["cases"]:
        if c["eligible"] == "yes" and c["status"] == "confirmed" and (
                not context_id or any(context_id in e.get("context_ids", ()) for e in c.get("evidence", []))):
            out.setdefault(c["key"], valid_case(c))
    return list(out.values())


def counts(spec, context_id=""):
    """{"opportunities", "occurred", "not_occurred", "unknown", "unresolved", "sessions", "outcomes"}. `outcomes`:
    (dimension, horizon) -> what was reported about the occasions on which it occurred, and for how many nothing was."""
    cases = comparable(spec, context_id)
    by = Counter(c["occurred"] for c in cases)
    happened = [c for c in cases if c["occurred"] == "yes"]
    outcomes = {}
    for key in dict.fromkeys((i["dimension"], i["horizon"]) for c in happened for i in c["impacts"]):
        o = {"of": len(happened), "reported": 0, "missing": 0, "helpful": 0, "harmful": 0, "negligible": 0,
             "labels": Counter(), "helpful_sizes": [], "harmful_sizes": [], "unimportant": 0}
        for c in happened:
            found = [i for i in c["impacts"] if (i["dimension"], i["horizon"]) == key and i["direction"] != "unknown"]
            o["reported" if found else "missing"] += 1
            for side in dict.fromkeys(i["direction"] for i in found):
                o[side] += 1
                sizes = [i["magnitude"] for i in found if i["direction"] == side and i["magnitude"] is not None]
                if side != "negligible" and sizes:
                    o[f"{side}_sizes"].append(max(sizes))
            o["labels"].update({(i["outcome"] or i["direction"]) for i in found})
            o["unimportant"] += any(i.get("assessment") == "not_important" for i in found)
        outcomes[key] = o
    return {"opportunities": len(cases), "occurred": by["yes"], "not_occurred": by["no"], "unknown": by["unknown"],
            "unresolved": sum(c["status"] == "tentative" or c["eligible"] == "unknown" for c in spec["cases"]) + sum(bool(c["open"]) for c in cases),
            "sessions": len({e["told"] for c in happened for e in c.get("evidence", []) if e["ok"]}), "outcomes": outcomes}


def describe(found):
    """"insufficient", "single observation", "repeated" or "mixed"."""
    if not found["occurred"]:
        return "insufficient"
    if found["occurred"] == 1:
        return "single observation"
    if any(sum(bool(o[k]) for k in ("helpful", "harmful", "negligible")) > 1 for o in found["outcomes"].values()):
        return "mixed"
    return "repeated"


def enough(found):
    """Whether this may be suggested to the user as a candidate."""
    return found["occurred"] >= NEEDED_CASES and found["sessions"] >= NEEDED_SESSIONS


def effects(found, side):
    """The benefits ("helpful") or costs ("harmful"), each with its own evidence. `major`: at least one was reported as major."""
    out = []
    for (dimension, horizon), o in found["outcomes"].items():
        if o[side]:
            sizes = sorted(o[f"{side}_sizes"])
            out.append({"dimension": dimension, "horizon": horizon, "count": o[side], "of": o["of"], "missing": o["missing"], "sizes": sizes,
                        "typical": median(sizes) if sizes else None, "major": 4 in sizes, "ignored": o["unimportant"] >= o[side]})
    return sorted(out, key=lambda e: (-(e["typical"] or 0), -e["count"], e["dimension"]))


# ---------------------------------------------------------------- change over time

def _known(spec, context_id=""):
    """Known cases with a day or month, oldest first."""
    return sorted((c for c in comparable(spec, context_id) if c["occurred"] != "unknown" and len(c["date"] or "") >= 7),
                  key=lambda c: (c["date"], c["key"]))


def trend(spec, context_id="", n=WINDOW):
    """Compares the last `n` known opportunities with the `n` before them. Without enough of them there is no label."""
    known = _known(spec, context_id)
    if len(known) < 2 * n:
        return {"behavior": "", "costs": "", "benefits": "", "known": len(known), "needed": 2 * n, "faded": False}
    before, last = known[-2 * n:-n], known[-n:]
    rate = [sum(c["occurred"] == "yes" for c in w) for w in (before, last)]

    def size(window, side):
        found = [max((i["magnitude"] for i in c["impacts"] if i["direction"] == side and i["magnitude"] is not None), default=None)
                 for c in window if c["occurred"] == "yes"]
        found = [x for x in found if x is not None]
        return median(found) if len(found) >= 2 else None

    def label(a, b, step):
        return "" if a is None or b is None else "less" if b <= a - step else "more" if b >= a + step else "same"
    return {"behavior": label(*rate, 2), "costs": label(size(before, "harmful"), size(last, "harmful"), 1),
            "benefits": label(size(before, "helpful"), size(last, "helpful"), 1), "known": len(known), "needed": 2 * n, "rates": rate,
            "from": [w[0]["date"] for w in (before, last)], "to": [w[-1]["date"] for w in (before, last)], "faded": rate == [0, 0]}


def _day(value):
    y, m, d = (value.split("-") + ["", ""])[:3]
    return date(int(y), int(m or 12), int(d or 28))


def last_opportunity(spec, context_id=""):
    return max((c["date"] for c in comparable(spec, context_id) if c["date"]), default="")


def valid_until(spec, review_days, context_id=""):
    """The day after which the current state is unknown unless a new opportunity was told, or "" without any date."""
    last = last_opportunity(spec, context_id)
    return (_day(last) + timedelta(days=review_days)).isoformat() if last else ""


def standing(spec, review_days, today, context_id=""):
    """"current" or "unknown": a time without opportunities says nothing about whether it still holds."""
    until = valid_until(spec, review_days, context_id)
    return "current" if until and until >= today.isoformat() else "unknown"


# ---------------------------------------------------------------- priority

def score(values):
    """{"score": 0-100 or None, "weight": covered points, "missing": names}. `values`: input -> 0 to 4, or None when unknown."""
    known = {k: v for k, v in values.items() if v is not None}
    weight = sum(WEIGHTS[k] for k in known)
    ready = known.keys() >= {"magnitude", "importance"} and weight >= NEEDED_WEIGHT
    return {"score": round(100 * sum(WEIGHTS[k] * v for k, v in known.items()) / (4 * weight)) if ready else None, "weight": weight,
            "missing": [k for k in WEIGHTS if k not in known], "values": dict(values)}


def inputs(spec, pattern, side, today, context_id="", active_goals=None):
    """The six inputs for one side. `active_goals`: IDs of goals that are active now, None when that isn't known."""
    found, shares = counts(spec, context_id), [e for e in effects(counts(spec, context_id), side) if not e["ignored"]]
    typical = [e["typical"] for e in shares if e["typical"] is not None]
    known = found["occurred"] + found["not_occurred"]
    seen = max((c["date"] for c in comparable(spec, context_id) if c["occurred"] == "yes" and c["date"]), default="")
    fits = None
    if last_opportunity(spec, context_id):
        fits = 0 if standing(spec, pattern["review_days"], today, context_id) == "unknown" else \
            4 if seen and (today - _day(seen)).days <= pattern["review_days"] else 2
    tried = {t["attempted"] for c in spec["cases"] for t in c.get("tries", [])} | {t["attempted"] for t in spec.get("tries", [])}
    return {"magnitude": max(typical) if typical else None, "importance": pattern["importance"],
            "goal": max((g["level"] for g in spec["goals"] if active_goals is None or g["id"] in active_goals), default=0),
            "recurrence": 4 * found["occurred"] / known if known else None, "applicability": fits,
            "opportunity": 4 if "attempted" in tried and spec["aim"] else 3 if "attempted" in tried else 2 if tried or spec["aim"] else 0}


def queues(spec, pattern, today, active_goals=None):
    """{"investigate": reason, "change": score, "reinforce": score}: only the lists it belongs in. A place there never allows
    using it in a chat."""
    if pattern["lifecycle"] == "retired" or pattern["verdict"] in ("rejected", "disagree") or pattern["muted"] \
            or pattern["snooze_until"] and pattern["snooze_until"] > today.isoformat():
        return {}
    found, out = counts(spec), {}
    major = any(e["major"] for e in effects(found, "harmful"))
    if found["unresolved"]:
        out["investigate"] = "Something it rests on changed or isn't settled yet."
    elif pattern["lifecycle"] in ("candidate", "investigating"):
        out["investigate"] = "It hasn't been looked at closely yet." if pattern["lifecycle"] == "candidate" else "You are exploring it."
    elif describe(found) == "mixed":
        out["investigate"] = "The same thing turned out differently on different occasions."
    if major:
        out["investigate"] = (out.get("investigate", "") + " At least one cost was major, even if most were smaller.").strip()
    if pattern["lifecycle"] in ("supported", "active", "changing"):
        for name, side in (("change", "harmful"), ("reinforce", "helpful")):
            if pattern["wants"] in (name, "both") and effects(found, side):
                out[name] = score(inputs(spec, pattern, side, today, active_goals=active_goals))
    return out


def opposite(spec):
    """Two contexts of one pattern where the same thing goes well in one and badly in the other: (one, other, dimension), or None.
    They may need different answers, so the user may want to split it."""
    sides = {}
    for cid in [c["id"] for c in spec["contexts"] if c["relation"] == "include"]:
        for at, o in counts(spec, cid)["outcomes"].items():
            side = "helpful" if o["helpful"] >= 2 and not o["harmful"] else "harmful" if o["harmful"] >= 2 and not o["helpful"] else ""
            if side:
                sides.setdefault(at, {}).setdefault(side, cid)
    return next(((both["helpful"], both["harmful"], key) for (key, _), both in sides.items() if len(both) == 2), None)


def suggestion(spec, pattern):
    """What the user may want to decide about its state, or "". Nothing changes by itself."""
    t = trend(spec)
    if pattern["lifecycle"] in ("active", "supported", "changing") and t["faded"]:
        return "dormant"
    if pattern["lifecycle"] == "active" and t["behavior"] and (t["behavior"] != "same" or t["costs"] in ("less", "more")):
        return "changing"
    if pattern["lifecycle"] == "dormant" and t.get("rates") and t["rates"][1]:
        return "reconsider"
    if pattern["lifecycle"] in ("candidate", "investigating") and enough(counts(spec)) and not counts(spec)["unresolved"]:
        return "supported"
    return ""


# ---------------------------------------------------------------- the words for it

def dimension(key, theirs=False):
    """The name of a dimension, for the user or (`theirs`) in a text about them."""
    name = DIMENSIONS.get(key, key)
    return re.sub(r"\bmyself\b", "themself", re.sub(r"\bI\b", "they", re.sub(r"\bme\b", "them", name))) if theirs else name


def evidence_text(found, theirs=False):
    """The counts in plain words, with what is missing next to what is known."""
    who = "the user" if theirs else "you"
    n, k = found["opportunities"], found["occurred"]
    known = k + found["not_occurred"]
    lines = [f"Of {n} comparable occasion{'s' if n != 1 else ''}, it happened on {k}" + (f" and not on {found['not_occurred']}" if found["not_occurred"] else "")
             + (f"; for {found['unknown']} {who} didn't say" if found["unknown"] else "") + "."] if known else []
    for (key, horizon), o in found["outcomes"].items():
        parts = [f"{label} on {count}" for label, count in o["labels"].most_common()]
        if o["missing"]:
            parts.append(f"unknown for {o['missing']}")
        if parts:
            name = dimension(key, theirs)
            lines.append(f"{name[0].upper()}{name[1:]}, {HORIZONS[horizon]}, on those {o['of']}: {', '.join(parts)}.")
    return lines


def card_text(spec, context_id=""):
    """The reviewed finding for a chat: claim, counts with what is unknown, an exception and the user's own aim. Nothing is ever
    trimmed: a text that gets too long is refused, because what would go first is what qualifies it."""
    found = counts(spec, context_id)
    if not found["occurred"]:
        raise ValueError("There is no confirmed occasion to tell of yet.")
    parts = [spec["claim"].rstrip(".") + ".", *evidence_text(found, True)]
    parts += [f"Exception: {c['text'].rstrip('.')}." for c in spec["components"] if c["kind"] == "exception" and c["status"] == "confirmed"][:2]
    if spec["aim"]:
        parts.append(f"What the user wants: {spec['aim'].rstrip('.')}.")
    text = " ".join(parts)
    if recall.tokens(text) > CARD_TOKENS:
        raise ValueError("The text for the chat would be too long. Shorten the finding or its exceptions; nothing is cut off by itself.")
    return text


def fits_facts(text, spec, context_id=""):
    """For a wording of the user's own: "" or what is wrong with it. A number that isn't among the counts could mislead later."""
    if not text.strip():
        return "Write what the agent may read."
    if recall.tokens(text) > CARD_TOKENS:
        return "Keep it shorter: about 90 words."
    allowed = set(re.findall(r"\d+", card_text(spec, context_id)))
    extra = [n for n in re.findall(r"\d+", text) if n not in allowed]
    return f"“{extra[0]}” isn't among the counts of this pattern." if extra else ""


# ---------------------------------------------------------------- does a message fit?

_CLAUSE = re.compile(r"[.,;:!?\n()\u2013\u2014]+|\s-\s|\b(?:and|but|so|because|then|although|though|while)\b", re.I)
_QUOTE = re.compile(r"[\"\u201c][^\"\u201d]*[\"\u201d]|(?<!\w)'[^']{3,}'(?!\w)")
_NEGATIVE = re.compile(r"\b(not|never|no|nothing|without|hardly|cannot|stopped|\w+n't)\b", re.I)
_MAYBE = re.compile(r"\b(if|imagine|suppose|supposing|hypothetically|would|might|what if|in theory|let's say)\b", re.I)
_ME = re.compile(r"\b(i|me|my|mine|myself|we|us|our)\b", re.I)
_OTHER = re.compile(r"^\W*(?:he|she|they|you|someone|somebody|people|everyone|(?:my|our|the|his|her|their)\s+\w+|(?!I\b)[A-Z][a-z]+)\s+(?:\w+\s+)?"
                    r"(?:is|are|was|were|has|have|had|keeps?|kept|does|did|always|never|\w+(?:s|ed))\b")
_ASKS_FOR_IT = re.compile(r"\b(pattern|habit|tendency|discover(?:y|ies)|what (?:usually |normally )?happens when i)\b", re.I)


def clauses(message):
    """[(reduced words, negative)] of what the user says about themself as a fact: nothing quoted, supposed or about others."""
    out, text = [], _QUOTE.sub(" ", (message or "").replace("\u2019", "'"))
    for sentence in re.split(r"(?<=[.!?])\s+|\n", text):
        if _MAYBE.search(sentence):
            continue
        mine = True
        for part in _CLAUSE.split(sentence):
            if not part or not part.strip():
                continue
            if _OTHER.search(part.strip()) and not re.match(r"\W*(I|we)\b", part.strip()):
                mine = False
            elif _ME.search(part):
                mine = True
            if mine and (words := recall._terms(part)):
                out.append((words, bool(_NEGATIVE.search(part))))
    return out


def phrase(text):
    """(reduced words, negative) of one cue."""
    return frozenset(recall._terms(text)), bool(_NEGATIVE.search((text or "").replace("\u2019", "'")))


def cue_words(text):
    words, negative = phrase(text)
    return sorted(("!" if negative else "") + w for w in words)


def said_words(message):
    """The cue words of a message for the index."""
    return sorted({("!" if negative else "") + w for words, negative in clauses(message) for w in words})


def fits(message, cues):
    """How many cue words the message shares when it has one phrase of every group and none that rules the pattern out; else 0."""
    said, everything = clauses(message), recall._terms(message)
    if any(words and words <= everything for words, _ in map(phrase, cues.get("exclude", ()))):
        return 0
    hits = 0
    for group in cues.get("groups", ()):
        best = max((len(words) for words, negative in map(phrase, group) if words
                    and any(words <= have and negative == no for have, no in said)), default=0)
        if not best:
            return 0
        hits += best
    return hits if cues.get("groups") else 0


def asks_by_name(message, title):
    """The user asks for this very pattern."""
    words = recall._terms(title)
    return bool(words) and bool(_ASKS_FOR_IT.search(message or "")) and words <= recall._terms(message)


def clean_cues(cues):
    """At most three groups of short phrases that say something. Without two groups or a phrase of two words, a shared topic
    alone would bring the pattern up, so it can't be suggested unasked."""
    def usable(phrases, least=1):
        return [p.strip()[:80] for p in phrases or () if isinstance(p, str) and len(phrase(p)[0]) >= least][:6]
    groups = [g for g in (usable(g) for g in (cues or {}).get("groups", ())[:3]) if g]
    if len(groups) == 1:
        groups = [g for g in (usable(groups[0], 2),) if g]
    return {"groups": groups, "exclude": usable((cues or {}).get("exclude"))}


def alike(a, b):
    """The share of words two claims have in common, from 0 to 1."""
    a, b = recall._terms(a), recall._terms(b)
    return len(a & b) / len(a | b) if a and b else 0.0


def month_name(value):
    return f"{MONTHS[int(value[5:7]) - 1]} {value[:4]}" if len(value or "") >= 7 else value or "date unknown"
