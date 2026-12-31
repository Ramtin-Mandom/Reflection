"""What can be worked out about an experiment without a model and without the database: how many occasions count, what the measured
values say, and whether an unsolicited invitation may be shown now (`docs/blueprint/life_experiment_plan.md`).

- A real occasion counts once, however many notes tell of it. Only a report of the user makes an occasion.
- What nobody said stays unknown. A missing value is never a zero, a "no" or a failed attempt.
- Two values are compared only when both were given on the very same scale. Averages come with the number of pairs behind them.
- Time passing never makes an invitation due. It only takes a restriction away.

An attempt is {"id", "rev", "status", "date", "condition", "amount", "values": {(measure ID, point): {"number", "text", "unknown"}}, ...}, the way
`app/experiment_repo.py` reads it. `measures` are those of every plan revision.
"""
import hashlib
import re
from collections import Counter
from datetime import datetime, timedelta

from app import recall

FORMATS = {"one": "One experience", "opportunity": "When the situation comes up", "repeated": "Repeated practice", "comparison": "Comparison of two ways",
           "measured": "Structured measurement"}
STATES = {"draft": "Draft", "active": "Active", "paused": "Paused", "finished": "Finished", "abandoned": "Abandoned"}
ATTEMPTS = {"tried": "Tried", "partly": "Partly tried", "planned": "Planned", "skipped": "Skipped", "no_opportunity": "No opportunity", "unclear": "Unclear"}
TYPES = {"scale": "Rating", "number": "Number", "yesno": "Yes or no", "choice": "One of several", "text": "A few words"}
POINTS = {"before": "before", "after": "after", "later": "later"}
CHAIN_STATES = {"open": "Open", "answered": "Answered", "inconclusive": "Inconclusive", "paused": "Paused", "irrelevant": "No longer relevant"}
BRANCHES = {"repeat": "Repeat it", "factor": "Change one factor", "explanation": "Test another explanation", "elsewhere": "Try it elsewhere", "exception": "Check an exception"}

QUIET_DAYS, QUIET_SESSIONS, OFFER_DAYS, REJECTED_DAYS = 14, 3, 14, 60
SAME_IDEA = 0.35                # from here on two ideas may be the same one, and an unclear case is held back too


def number(value):
    """3.5 as "3.5", 3.0 as "3"."""
    return f"{round(value, 2):g}"


def plural(n, one, many=None):
    return f"{number(n)} {one if n == 1 else many or one + 's'}"


# ---------------------------------------------------------------- values

def clean_measure(m, position=0):
    """A measure with every field, checked. Raises ValueError with what to change."""
    label, kind = " ".join((m.get("label") or "").split()), m.get("type") or "scale"
    if not label:
        raise ValueError("Give each thing you want to note a name")
    if kind not in TYPES:
        raise ValueError(f"unknown type: {kind!r}")
    points = [p for p in POINTS if p in (m.get("points") or ["after"])]
    if not points:
        raise ValueError(f"Choose when to note “{label}”")
    low, high = m.get("low"), m.get("high")
    if kind == "scale":
        low, high = 0 if low is None else float(low), 10 if high is None else float(high)
    if low is not None and high is not None and not low < high:
        raise ValueError(f"The lowest value of “{label}” has to be below the highest")
    choices = [c.strip() for c in m.get("choices") or [] if c.strip()]
    if kind == "choice" and len(set(choices)) < 2:
        raise ValueError(f"“{label}” needs at least two choices")
    return {"key": m.get("key") or f"m{position + 1}", "label": label[:80], "type": kind, "unit": (m.get("unit") or "").strip()[:20], "low": low, "high": high,
            "low_label": (m.get("low_label") or "").strip()[:60], "high_label": (m.get("high_label") or "").strip()[:60], "points": points,
            "choices": choices if kind == "choice" else []}


def clean_value(measure, raw):
    """One answer as {"number", "text", "unknown"}. None or "" is "I don't know", kept as such. Raises ValueError outside the scale."""
    if raw is None or isinstance(raw, str) and not raw.strip():
        return {"number": None, "text": "", "unknown": 1}
    label, kind = measure["label"], measure["type"]
    if kind == "yesno":
        yes = {True: 1.0, False: 0.0, "yes": 1.0, "no": 0.0}.get(raw.strip().lower() if isinstance(raw, str) else raw)
        if yes is None:
            raise ValueError(f"Answer “{label}” with yes or no, or leave it unknown")
        return {"number": yes, "text": "", "unknown": 0}
    if kind in ("scale", "number"):
        try:
            value = float(str(raw).replace(",", "."))
        except ValueError:
            raise ValueError(f"“{label}” needs a number") from None
        if not abs(value) < 1e12:
            raise ValueError(f"“{label}” needs a number")
        if measure["low"] is not None and value < measure["low"] or measure["high"] is not None and value > measure["high"]:
            raise ValueError(f"“{label}” goes from {number(measure['low'])} to {number(measure['high'])}" if None not in (measure["low"], measure["high"])
                             else f"That value is outside what “{label}” allows")
        return {"number": value, "text": "", "unknown": 0}
    text = str(raw).strip()
    if kind == "choice" and text not in measure["choices"]:
        raise ValueError(f"“{text}” isn't one of the choices for “{label}”")
    return {"number": None, "text": text[:600], "unknown": 0}


def scale(measure):
    """What has to agree before two values may be compared. Another range, unit or anchor is another scale."""
    return (measure["key"], measure["label"].casefold(), measure["type"], measure["unit"].casefold(), measure["low"], measure["high"], measure["low_label"].casefold(),
            measure["high_label"].casefold(), tuple(measure["choices"]))


# ---------------------------------------------------------------- counting

def happened(attempts):
    """The occasions on which something was tried. One that may be the same as another isn't settled and counts nowhere yet."""
    return [a for a in attempts if a["status"] in ("tried", "partly") and not a.get("maybe")]


def progress(plan, attempts, reported=()):
    """{"tried", "partly", ..., "recorded", "toward", "target", "reported"}. `recorded`: the occasions on which something was tried. `toward`: what
    counts for the target by the rule the plan agreed on. `reported`: a total the user gave, never added to what is documented."""
    unsettled = sum(bool(a.get("maybe")) for a in attempts)
    attempts = [a for a in attempts if not a.get("maybe")]
    by = Counter(a["status"] for a in attempts)
    full = [a for a in attempts if a["status"] == "tried" or a["status"] == "partly" and plan["partly_counts"]]
    attempts_unit = plan["unit"] == "attempts"
    toward = len(full) if attempts_unit else sum(a["amount"] or 0 for a in full)
    totals = [r["amount"] for r in reported if r["kind"] == "attempts" and r["amount"] is not None]
    return {**{k: by[k] for k in ATTEMPTS}, "recorded": by["tried"] + by["partly"], "toward": toward, "target": plan["target"], "unit": plan["unit"], "unsettled": unsettled,
            "without_amount": 0 if attempts_unit else sum(a["amount"] is None for a in full), "reported": totals[-1] if totals else None}


def progress_text(p):
    """ "3 of 5 attempts recorded." The parts that differ stand on their own."""
    if p["unit"] == "attempts":
        head = f"{number(p['toward'])} of {plural(p['target'], 'attempt')} recorded" if p["target"] else f"{plural(p['toward'], 'attempt')} recorded"
    else:
        head = f"{number(p['toward'])} of {number(p['target'])} {p['unit']} recorded" if p["target"] else f"{number(p['toward'])} {p['unit']} recorded"
        head += f" on {plural(p['recorded'], 'occasion')}"
    rest = []
    if p["reported"] is not None and p["reported"] != p["recorded"]:
        rest.append(f"{number(p['reported'])} reported · {p['recorded']} documented")
    if p["partly"]:
        rest.append(f"{p['partly']} partly tried")
    rest += [f"{p[k]} {ATTEMPTS[k].lower()}" for k in ("planned", "skipped", "no_opportunity", "unclear") if p[k]]
    if p["unsettled"]:
        rest.append(f"{p['unsettled']} may be told twice")
    if p["without_amount"]:
        rest.append(f"{p['without_amount']} without an amount")
    return " · ".join([head, *rest])


def fraction(p):
    """How full a progress bar is, or None when there is no honest denominator."""
    return min(1.0, p["toward"] / p["target"]) if p["target"] and not p["without_amount"] else None


def _scales(measures):
    out = {}
    for m in measures:
        out.setdefault(scale(m), []).append(m)
    return out


def _value(attempt, ids, point):
    for i in ids:
        v = attempt["values"].get((i, point))
        if v is not None:
            return v
    return None


def comparisons(measures, attempts):
    """What the values say, one row per scale: {"label", "type", "of", "pairs": [change], "mean", "missing", "yes", "no", "unknown", "answers", "conditions"}.
    `of`: the occasions tried under a plan that asked for it. A pair needs both values on one occasion."""
    out, tried = [], happened(attempts)
    for group in _scales(measures).values():
        m, ids = group[0], [x["id"] for x in group]
        revs = {x["rev"] for x in group}
        asked = [a for a in tried if a["rev"] in revs]
        if not asked:
            continue
        row = {"label": m["label"], "type": m["type"], "unit": m["unit"], "of": len(asked), "pairs": [], "mean": None, "missing": 0, "yes": 0, "no": 0, "unknown": 0,
               "answers": Counter(), "conditions": {}, "single": [], "range": (m["low"], m["high"]), "plan_revisions": sorted(revs)}
        if m["type"] in ("scale", "number") and {"before", "after"} <= set(m["points"]):
            for a in asked:
                before, after = (_value(a, ids, p) for p in ("before", "after"))
                if before and after and before["number"] is not None and after["number"] is not None:
                    change = after["number"] - before["number"]
                    row["pairs"].append(change)
                    row["conditions"].setdefault(a["condition"], []).append(change)
                else:
                    row["missing"] += 1
            if row["pairs"]:
                row["mean"] = sum(row["pairs"]) / len(row["pairs"])
        else:
            for a in asked:
                found = [v for v in (_value(a, ids, p) for p in m["points"]) if v is not None and not v["unknown"]]
                if not found:
                    row["unknown"] += 1
                elif m["type"] == "yesno":
                    row["yes" if found[-1]["number"] else "no"] += 1
                elif m["type"] in ("scale", "number"):
                    row["single"].append(found[-1]["number"])
                    row["conditions"].setdefault(a["condition"], []).append(found[-1]["number"])
                else:
                    row["answers"][found[-1]["text"]] += 1
        out.append(row)
    return out


def _signed(x):
    return f"+{number(x)}" if x > 0 else number(x)


def _listed(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def findings(measures, attempts):
    """The lines under the progress, as facts the user can check. Never why something happened."""
    out = []
    rows = comparisons(measures, attempts)
    names = Counter(r["label"].casefold() for r in rows)
    for r in rows:
        label = r["label"]
        if names[label.casefold()] > 1:
            plans = ", ".join(f"P{rev}" for rev in r["plan_revisions"])
            low, high = r["range"]
            detail = f"{number(low)}–{number(high)} scale, {plans}" if r["type"] == "scale" else plans
            label = f"{label} ({detail})"
        if r["pairs"]:
            n, up, down = len(r["pairs"]), sum(x > 0 for x in r["pairs"]), sum(x < 0 for x in r["pairs"])
            days = "the one occasion" if n == 1 else f"both occasions" if n == 2 else f"all {n} occasions"
            sizes = _listed([number(abs(x)) for x in r["pairs"]])
            if up == n or down == n:
                out.append(f"{label} {'rose' if up else 'fell'} on {days} rated twice, by {sizes}.")
            else:
                same = n - up - down
                out.append(f"{label}, rated twice on {plural(n, 'occasion')}: up on {up}, down on {down}" + (f", unchanged on {same}." if same else "."))
            if n > 1:
                out.append(f"The average change was {_signed(r['mean'])} across those {n} pairs.")
        elif r["type"] in ("scale", "number") and r["missing"]:
            out.append(f"{label}: no occasion has both ratings yet, so there is nothing to compare.")
        if r["missing"] and r["pairs"]:
            out.append(f"{plural(r['missing'], 'occasion has', 'occasions have')} only one or no rating for {label}.")
        if r["type"] == "yesno" and r["yes"] + r["no"]:
            out.append(f"{label}: yes on {r['yes']} of {plural(r['yes'] + r['no'], 'occasion')} with an answer." + (f" {r['unknown']} unknown." if r["unknown"] else ""))
        if r["single"]:
            out.append(f"{label}: {_listed([number(x) for x in r['single']])}" + (f" {r['unit']}" if r["unit"] else "") + (f". {r['unknown']} unknown." if r["unknown"] else "."))
        if r["answers"]:
            if r["type"] == "choice":
                out.append(f"{label}: " + ", ".join(f"{k} ({v})" for k, v in r["answers"].most_common()) + (f". {r['unknown']} unknown." if r["unknown"] else "."))
        named = {k: v for k, v in r["conditions"].items() if k}
        if len(named) > 1:
            what = "average change" if r["pairs"] else "average"
            out.append(f"{label} by way: " + "; ".join(f"{k}: {plural(len(v), 'occasion')}, {what} {(_signed if r['pairs'] else number)(sum(v) / len(v))}" for k, v in sorted(named.items()))
                       + ". The days, tasks and order differ, so this alone doesn't show what caused it.")
    ways = Counter(a["condition"] for a in happened(attempts) if a["condition"])
    if len(ways) > 1:
        order = " → ".join(a["condition"] for a in sorted(happened(attempts), key=lambda a: a["date"] or "9") if a["condition"] and a["date"])
        out.append("Occasions per way: " + ", ".join(f"{k} {v}" for k, v in sorted(ways.items())) + (f" (in the order {order})." if order else "."))
    return out


# ---------------------------------------------------------------- the same idea again

def marks(text):
    """Marks of the words, so that an idea can be recognized without keeping its wording."""
    return sorted({hashlib.sha256(w.encode()).hexdigest()[:12] for w in recall._terms(text)})


def alike(a, b):
    """Whether two ideas could be one: {"marks", "source"}. The same strategy of the same pattern is, whatever its new title says."""
    x, y = set(a["marks"]), set(b["marks"])
    words = len(x & y) / len(x | y) if x | y else 0.0
    inside = len(x & y) / min(len(x), len(y)) if x and y else 0.0
    if a.get("source") and a.get("source") == b.get("source"):
        return True
    return words >= SAME_IDEA or inside >= 0.7 and min(len(x), len(y)) >= 3


# ---------------------------------------------------------------- when to stay quiet

_LISTEN = re.compile(r"\b(just|only) (want|need|wanted|needed)( you)? to (listen|vent|be heard|talk|get (this|it) (out|off))|\bjust (listen|hear me)\b|"
                     r"\b(no|not|don'?t|do not|stop|without)\b[^.?!]{0,30}\b(advice|advise|suggest\w*|tips|solutions?|fix(es|ing)?|experiments?|homework)\b|"
                     r"\bi (just )?need to vent\b", re.I)


def wants_quiet(text):
    """The user asks to be heard, or not to get advice."""
    return bool(_LISTEN.search((text or "").replace("’", "'")))


def _at(stamp):
    return datetime.fromisoformat(stamp)


def in_quiet_hours(now, hours):
    """`hours`: "22-8" in local time, or ""."""
    m = re.fullmatch(r"(\d{1,2})-(\d{1,2})", hours or "")
    if not m:
        return False
    start, end = int(m[1]) % 24, int(m[2]) % 24
    return start <= now.hour < end if start < end else now.hour >= start or now.hour < end if start != end else False


def held(idea, now, session_id, *, displays=(), completed=(), experiments=(), offers=(), finishes=()):
    """Why this idea may not be shown now, or "". Every limit applies; the strictest wins.

    `now`: aware local time. `displays`: [{"workflow", "session_id", "day", "shown_utc"}] of every unsolicited prompt. `completed`: when formal
    sessions were completed (UTC). `experiments`: [{"state", "marks", "source"}] that aren't finished. `offers`: earlier ones with "state", "marks",
    "source", "keys", "expires_utc", "decided_utc", "created_utc". `finishes`: when an experiment was finished or abandoned (UTC)."""
    if any(d["session_id"] == session_id for d in displays):
        return "conversation"
    if any(d["day"] == now.date().isoformat() for d in displays):
        return "day"
    shared = [d["shown_utc"] for d in displays if d["workflow"] in ("life_experiment", "second_take")]
    if shared:
        last = max(shared, key=_at)
        if now - _at(last) < timedelta(days=QUIET_DAYS):
            return "recent"
        if sum(_at(c) > _at(last) for c in completed) < QUIET_SESSIONS:
            return "sessions"
    if any(now - _at(f) < timedelta(days=QUIET_DAYS) for f in finishes):
        return "finished"
    if any(e["state"] == "active" for e in experiments):
        return "active"
    if any(alike(idea, e) for e in experiments):
        return "same"
    for o in offers:
        if o["state"] == "shown" and (not o["expires_utc"] or _at(o["expires_utc"]) > now):
            return "open"
        if not alike(idea, o):
            continue
        if o["state"] == "never":
            return "never"
        if o["state"] == "rejected":
            if now - _at(o["decided_utc"] or o["created_utc"]) < timedelta(days=REJECTED_DAYS):
                return "rejected"
            if not set(idea["keys"]) - set(o["keys"]):
                return "nothing new"
        elif not set(idea["keys"]) - set(o["keys"]):        # ignored, dismissed, saved or used before: it isn't brought up again by itself
            return "nothing new"
    return ""


# ---------------------------------------------------------------- a short answer to one open question

_YES = re.compile(r"(yes|yeah|yep|yup|sure|ok|okay|accept|yes please|let'?s do (it|that|this)|i'?d like (that|to)|sounds good|add it|yes,? (add it|let'?s do (it|that)|i accept|please|sure))[.! ]*", re.I)
_NO = re.compile(r"(no|nope|no thanks|no thank you|not interested|reject)[.! ]*", re.I)


def clear_answer(text):
    """ "yes" or "no" when the whole message is nothing but that, else "". “Yes, but later” is neither, and so is a quotation."""
    text = " ".join((text or "").replace("’", "'").split())
    return "yes" if _YES.fullmatch(text) else "no" if _NO.fullmatch(text) else ""


# ---------------------------------------------------------------- the chain

def ancestors(parents, eid):
    """The IDs above an experiment. `parents`: ID -> parent ID or None."""
    out = []
    while (eid := parents.get(eid)) and eid not in out:
        out.append(eid)
    return out


def branch(parents, eid):
    """The experiment with everything below it, parents first."""
    out = [eid]
    for i in out:
        out += [k for k, v in parents.items() if v == i and k not in out]
    return out


# ---------------------------------------------------------------- what to note, as the user writes it

MEASURE_HELP = "One per line, or leave it empty. For example:\nWillingness: 0-10, before and after\nFocus: 1 (scattered) - 5 (sharp)\nContinued: yes/no\nMinutes: number\nPlace: home / library"
_RANGE = re.compile(r"(-?\d+(?:\.\d+)?)\s*(?:\(([^)]*)\))?\s*(?:-|–|to)\s*(-?\d+(?:\.\d+)?)\s*(?:\(([^)]*)\))?")


def read_measures(text, known=()):
    """The lines of `MEASURE_HELP` as measures. One that keeps its name keeps its key, so earlier values stay comparable where the scale is the same."""
    keys, out = {m["label"].casefold(): m["key"] for m in known}, []
    for line in filter(None, (x.strip() for x in text.splitlines())):
        label, _, what = line.partition(":")
        label, m = " ".join(label.split()), {"points": ["after"]}
        what, times = re.subn(r"[, ]*\b(before|after|later)\b(?:\s*(?:,|and)\s*(?=before|after|later))?", "", what)
        if times:
            m["points"] = [p for p in POINTS if re.search(rf"\b{p}\b", line.partition(":")[2])]
        what = what.strip(" ,")
        span = _RANGE.fullmatch(what)
        if span:
            m.update(type="scale", low=float(span[1]), high=float(span[3]), low_label=span[2] or "", high_label=span[4] or "")
        elif what.lower().replace(" ", "") in ("yes/no", "yesorno"):
            m.update(type="yesno")
        elif "/" in what:
            m.update(type="choice", choices=[c.strip() for c in what.split("/")])
        elif what.lower().startswith("number"):
            m.update(type="number", unit=what[6:].strip(" ()"))
        elif what.lower() in ("words", "text", "a few words"):
            m.update(type="text")
        elif not what:
            m.update(type="scale", low=0, high=10)
        else:
            raise ValueError(f"I can't read “{line}”. Write it like “Willingness: 0-10, before and after”")
        if label.casefold() in keys:
            m["key"] = keys[label.casefold()]
        out.append(clean_measure({**m, "label": label}, len(out)))
    return out


def measure_lines(measures):
    """The other way round, for editing."""
    out = []
    for m in measures:
        if m["type"] == "scale":
            what = number(m["low"]) + (f" ({m['low_label']})" if m["low_label"] else "") + " - " + number(m["high"]) + (f" ({m['high_label']})" if m["high_label"] else "")
        else:
            what = {"yesno": "yes/no", "choice": " / ".join(m["choices"]), "number": "number" + (f" ({m['unit']})" if m["unit"] else ""), "text": "words"}[m["type"]]
        out.append(f"{m['label']}: {what}" + ("" if m["points"] == ["after"] else ", " + " and ".join(m["points"])))
    return "\n".join(out)
