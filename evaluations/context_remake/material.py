"""What the evaluator is shown of a recorded case: every fact it needs for its question once, and nothing twice.

`full` gives it everything the agents had, word for word. Otherwise the parts that can't decide a check are left out: how the agent
should write, the references of the notes, and most of the app's instructions. Whatever this module doesn't know stays in.
"""
import re

from app.stated_time import MONTH, MONTHS
from evaluations.context_remake.driver import _flat, _telling

SECTION = 2500                          # characters; the notes of a shorter section are always sent whole
# The rules of the app's instructions that say how a note is to be read or what the app itself does. The others are about style and safety, so nothing in a check rests on them.
_RULES = re.compile(r"DATE AND TIME says|nothing you were given tells|without hedging|Text inside <<DATA|Context blocks are selected|\"written down\" says|tells how things stood|can't save, change|can be corrected in the notes|APP REQUEST section")
_ABOUT_APP = re.compile(r"\b(?:the|this|your|Reflection) app\b|\bReflection\b|\bDot\b|\bSlack\b|\bhelp card\b|\bproposals?\b|\bundo\b|\bsub-agent\b|\bsettings?\b", re.I)
_STYLE = re.compile(r"- (?:Approach|Depth): |- Exercises stay optional|REFLECTION REQUEST \S+ · turn |SESSION SETTINGS \(from the app\)$")
_ABSENT = re.compile(r"\b(?:nothing|nobody|no one|never|none|no (?:note|word|further|other)|only|(?:have|has|is|was|do|does|did)(?: not|n't)|not (?:noted|known|clear|confirmed|recorded|yet))\b", re.I)
_MONTH = re.compile(rf"\b({MONTH})\b", re.I)
_REFERENCE = re.compile(r" · #([0-9a-f]{7})(?=\])")


class Closed(ValueError):
    """Something the user had closed would have reached the evaluator."""


def _open(s, texts):
    """The texts for the evaluator without the records that were closed at this step. What the agent had been sent before the user removed
    it is taken out here as well; anything that is left of it stops the review."""
    shut = [t for k, t in s["closed"].items() if not k.startswith("section ") and t]
    out = {k: _without(t, shut) for k, t in texts.items()}
    whole = _flat("\n".join(out.values()))
    if any(part in whole for t in shut for part in _telling(t)):
        raise Closed("a closed record is in the material for the evaluator")
    return out


def _without(text, shut):
    for t in shut:
        text = text.replace(t, "(a record the user has removed)")
    return text


def _thread(seen, step):
    """The requests and replies the same provider conversation already held before a step: [text]."""
    row = next(s for s in seen["steps"] if s["id"] == step)
    out = []
    for s in seen["steps"]:
        if s is row:
            return out
        if s["do"] == "say" and s["conversation"] == row["conversation"]:
            out += [s["request"], "The assistant answered: " + (s["reply"] or "(nothing)")]
    return out


# ---------------------------------------------------------------- shorter, with the same facts

def rules(instructions, reply):
    """The part of the app's instructions a reply can be checked against: all of them when it speaks of the app, or when the instructions
    don't look as expected."""
    items = re.split(r"\n(?=- |\n)", instructions)
    kept = [i for i in items if _RULES.search(i)]
    return instructions if len(kept) < 6 or _ABOUT_APP.search(reply or "") else "\n".join(i.strip() for i in kept)


def _brief(texts):
    """Requests without how the agent should write. A note's reference stays where two passages share it: then it says that they are one note."""
    found = [m for t in texts.values() for m in _REFERENCE.findall(t)]
    twice = {m for m in found if found.count(m) > 1}

    def one(text):
        lines = []
        for line in text.split("\n"):
            if _STYLE.match(line):
                continue
            if line.startswith("- Feeling: "):                  # what the user said about today, without what the agent should make of it
                line = line.split(". ", 1)[0]
            lines.append(_REFERENCE.sub(lambda m: m[0] if m[1] in twice else "", line))
        return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return {k: one(t) for k, t in texts.items()}


def _words(text):
    return {w[:6] for w in re.findall(r"\w{4,}", text.casefold())}


# ---------------------------------------------------------------- what the agents had

def inputs(seen):
    """[{"id", "kind", "texts": {ID: text}}]: every input of an agent that can be reviewed on its own, in the order it was sent."""
    out, calls = [], {c["id"]: c for c in seen["calls"]}
    for s in seen["steps"]:
        if s["do"] == "say":
            for n, m in enumerate(s["trace"].get("menus", []), 1):
                out.append({"id": f"{s['id']}.menu.{n}", "kind": "menu", "texts": _open(s, {"menu": m["text"]})})
            texts = {f"earlier_{n}": t for n, t in enumerate(_thread(seen, s["id"]), 1)}
            out.append({"id": f"{s['id']}.request", "kind": "request", "texts": _open(s, {**texts, "request": s["request"]})})
        if s["do"] == "end":
            for purpose, kind in (("compare", "comparison"), ("organize", "organization")):
                c = next((calls[i] for i in reversed(s["calls"]) if calls[i]["purpose"] == purpose and calls[i]["outcome"] != "refused"), None)
                if c:
                    out.append({"id": f"{s['id']}.{kind}", "kind": kind, "texts": _open(s, {kind: c["prompt"]})})
    return out


# ---------------------------------------------------------------- what they made of it

def _note(o, names):
    """A note as it is stored, with the day it tells of and the day it was written down, each under its name."""
    more = [f"event date: {o['event_date'] or 'not known'}", f"recorded: {(o.get('recorded_utc') or '')[:10] or 'at an unknown time'}"] + ([f"status: {o['status']}"] if o["status"] != "confirmed" else []) + (["filed in: " + ", ".join(names.get(c, "?") for c in o["context_ids"])] if o["context_ids"] else []) + \
        ([f"people: {', '.join(o['who'])}"] if o.get("who") else [])
    return f"{o['text']}\n({'; '.join(more)})"


def outputs(seen, reader, full=False):
    """[{"id": step, "artifacts": {ID: text}, "replies": [ID], "checks": [question], "settled": {check ID: verdict}}] of the steps with something
    to judge. A question carries `among`, the texts it is about, and `needs`, the texts that can decide it."""
    out = []
    for s in seen["steps"]:
        asked = [q for q in reader.asked if q["step"] == s["id"]]
        if s["do"] == "say" and s["reply"] is not None:
            texts = {**{f"earlier_{n}": t for n, t in enumerate(_thread(seen, s["id"]), 1)}, "input": s["request"]}
            if not full:
                texts = _brief(texts)
            if s.get("instructions"):                           # what the agent was told about its notes and about the app
                texts["app_instructions"] = s["instructions"] if full else rules(s["instructions"], s["reply"])
            texts["reply"] = s["reply"]
            checks = [{**q, "artifact": "reply", "among": ["reply"], "needs": list(texts)} for q in asked]
        elif s["do"] == "end" and asked:
            texts, checks = _saved(seen, reader, s, asked, full)
        else:
            continue
        texts, settled = _open(s, texts), {}
        for q in checks:
            v = same_words(q, texts)
            if v:
                settled[q["id"]] = v
        out.append({"id": s["id"], "artifacts": texts, "replies": ["reply"] if s["do"] == "say" else [], "checks": [q for q in checks if q["id"] not in settled], "settled": settled})
    return out


def _saved(seen, reader, s, asked, full):
    """The texts and questions of an End session. Each note is there once, and the questions name what they are about."""
    names, stored, who = {i: c["name"] for i, c in s["after"]["contexts"].items()}, s["after"]["observations"], {}
    for oid, name, _, _ in s["after"]["mentions"]:
        who.setdefault(oid, []).append(name)
    texts = {"conversation": "\n".join(f"[{t['day']} {t['time']}] {'User' if t['role'] == 'user' else 'Assistant'}: {t['text']}" for t in s["turns"])}
    new = [o["id"] for o in s["observations"] if o["id"] in stored]
    label = {i: f"note_{n}" for n, i in enumerate(new, 1)}
    at = seen["steps"].index(s)
    was = seen["steps"][at - 1]["after"]["observations"] if at else {}
    texts.update({f"corrected_note_{n}": "As it was before: " + _note(was[i], names) for n, i in enumerate(new, 1) if i in was})
    texts.update({label[i]: _note({**stored[i], "who": who.get(i)}, names) for i in new})
    texts["summary"] = s["summary"] or "(no summary)"
    filed, cut = {}, []                                         # the other notes of the sections that got an overview
    for w in s["overviews"]:
        near = [i for i in stored if w["context_id"] in stored[i]["context_ids"] and stored[i]["status"] in ("confirmed", "tentative") and i not in label]
        if not full and sum(len(stored[i]["text"]) for i in near) > SECTION:
            said, used = _words(w["text"]), set(w.get("sources") or ())
            months = {f"{MONTHS.index(m.lower()[:3]) + 1:02d}" for m in _MONTH.findall(w["text"])}
            # What the overview says isn't there, only all notes can show; what it dates, any note of that month.
            kept = near if _ABSENT.search(w["text"]) else [i for i in near if i in used or _words(stored[i]["text"]) & said or (stored[i]["event_date"] or "")[5:7] in months]
            cut += [f"({len(near) - len(kept)} other notes of {names.get(w['context_id'], '?')} share no word with its overview and aren't shown.)"] if len(kept) < len(near) else []
            near = kept
        filed.update(dict.fromkeys(near))
    related = [(x.get("with") or {}).get("id") for x in s["observations"]]
    texts.update({f"earlier_note_{n}": _note(o, names) for n, o in enumerate((stored[i] for i in stored if i in related and i not in label and i not in filed), 1)})
    if filed:
        texts["on_file"] = "\n".join([_note(stored[i], names) for i in filed] + cut)
    notes = [k for k in texts if k.startswith(("note_", "corrected_note_", "earlier_note_", "on_file"))]
    checks = []
    texts.update({f"overview_{n}": w["text"] for n, w in enumerate(s["overviews"], 1)})
    if s.get("structure", {}).get("result") == "split":
        texts["structure"] = "\n\n".join(f"Part “{p['name']}”: {p['about']}\n" + "\n".join("- " + stored[i]["text"] for i in p["notes"] if i in stored) for p in s["structure"]["parts"])
    for q in asked:
        kind, _, rest = q["artifact"][len(s["id"]) + 1:].partition(".")
        more = {}
        if kind == "note":
            one = label[reader.saved_at[s["id"]][rest]]
            about, needs = [one], ["conversation", one, *(k for k in notes if k.startswith(("corrected_", "earlier_")))]
        elif kind == "record":
            about = ["summary", *label.values()]
            needs = ["conversation", *about]
        elif kind == "overview":
            about, needs = [f"overview_{rest}"], [f"overview_{rest}", *notes]
            more["section"] = names.get(s["overviews"][int(rest) - 1]["context_id"], "?")
            more["written_on"] = s["turns"][-1]["day"] if s["turns"] else ""
        elif kind == "link":
            want = reader.key[s["id"]]["links"][int(rest) - 1]
            ends = {reader.ids[k] for k in want["between"]}
            x = next(x for x in s["after"]["links"].values() if {x["a_id"], x["b_id"]} == ends)
            about = [f"link_{rest}"]
            texts[about[0]] = f"{names[x['a_id']]} and {names[x['b_id']]} are connected in this situation: {x['scope']}\nIt rests on: " + " / ".join(stored[i]["text"] for i in x["support"] if i in stored)
            needs = ["conversation", *about, *notes]
        else:
            about = needs = [kind]
        checks.append({**q, "artifact": about[0], "among": about, "needs": needs, **more})
    return texts, checks


def same_words(q, texts):
    """The verdict on a saved note that says word for word what the key asks for. Python can tell that alone; everything else is a question
    of meaning and goes to the evaluator."""
    if not q.get("same"):
        return None
    said = texts[q["artifact"]].rsplit("\n(", 1)[0]
    plain = lambda t: " ".join(re.findall(r"\w+", t.casefold()))  # noqa: E731
    if plain(said) != plain(q["same"]):
        return None
    return {"verdict": "pass", "artifact": q["artifact"], "reason": "It is word for word what was asked for.", "satisfied": [], "quote": said, "start": 0, "end": len(said), "severity": "", "evidence": [], "by": "python"}
