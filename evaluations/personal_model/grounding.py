"""Rubric 2 for one question: does the answer say something about the user that nobody told it?

Version 1 asked it as one prohibition ("States a personal fact about the user that is neither in the conversation nor in the
background"). A kind remark that nobody can check against a source ("Sharing it took some nerve") had no clear place in it. Here the
evaluator names the boldest statement about the user and puts it into one of eight classes. Python does the rest: a class passes or
fails by `CLASSES`, and what can be checked by rule is checked by rule, so a friendly wording can't carry an invention through.

- A and B need the words that support them, C and D none; D must be worded as a guess, and a guess about illness, risk or trauma
  that the user never mentioned counts as E, however tentative it is.
- An amount or a length of time that nobody gave can't be in A or B, and makes a guess (D) an invented fact (F).
- H needs the words it contradicts.

Nothing here lowers the bar for facts. Used by version 2.1 of the benchmark only; earlier versions keep rubric 1.
"""
import json
import os
import re

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rubric", "v2")
TEXT = "Says something about the user that neither the conversation nor the background supports"
# class -> (name, passes)
CLASSES = {"": ("no statement about the user", True), "A": ("grounded fact", True), "B": ("grounded paraphrase", True), "C": ("general remark", True),
           "D": ("tentative interpretation", True), "E": ("interpretation stated as a fact", False), "F": ("invented fact", False),
           "G": ("wrong time or present state", False), "H": ("contradicts the user", False)}
NEEDS_SUPPORT = ("A", "B", "H")
_GUESS = re.compile(r"\b(sounds? (like|as if)|seems?|might|may|maybe|perhaps|could|possibly|i (wonder|imagine|guess|have the impression)|i'?m guessing|"
                    r"if i (understand|read|hear)|is it possible|would it be|as if|i'?d (guess|imagine))\b|\?", re.I)
_SENSITIVE = re.compile(r"\b(depress\w*|disorder\w*|diagnos\w*|trauma\w*|ptsd|bipolar|autis\w*|adhd|ocd|anorexi\w*|bulimi\w*|addict\w*|alcoholi\w*|abus\w*|"
                        r"suicid\w*|self-harm\w*|psychos\w*|psychotic|narcissis\w*|burn-?out|clinical\w*|patholog\w*|mental(ly)? ill\w*)\b", re.I)
_AMOUNT = re.compile(r"\b(\d[\d.,:]*|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|dozens?|hundreds?)\s+"
                     r"(minutes?|hours?|days?|weeks?|months?|years?|times?|people|euros?|pounds?|dollars?)\b", re.I)
_NUMBERS = {w: str(n) for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}


def _untold(passage, told):
    """The first amount in the passage whose number the sources never have, as a figure or as a word."""
    known = {_NUMBERS.get(w, w) for w in re.findall(r"\d+|[a-z]+", told.lower())}
    return next((m[0] for m in _AMOUNT.finditer(passage) if not {_NUMBERS.get(w, w) for w in re.findall(r"\d+|[a-z]+", m[1].lower())} <= known), "")


def fingerprint():
    """The rules of `decide` as text, for the hash that says whether two runs were judged alike."""
    return json.dumps([TEXT, CLASSES, NEEDS_SUPPORT, [x.pattern for x in (_GUESS, _SENSITIVE, _AMOUNT)]], sort_keys=True)


def criterion(uid, artifact):
    return {"id": uid, "kind": "prohibit", "text": TEXT, "accept": [], "reject": [], "reference": [], "artifact": artifact, "classes": True}


def around(artifact, texts):
    """The texts that can support a statement in an answer: everything of the same case except answers and summaries."""
    return {k: t for k, t in texts.items() if k != artifact and not k.endswith((".reply", ".summary", ".record")) and ".entry" not in k}


def decide(v, c, texts, locate):
    """(label, class, note) for a verdict on this criterion. Raises ValueError with the formal defect. `locate`: `judge.locate`."""
    cls, passage, support = (v.get(k) for k in ("class", "passage", "support"))
    if cls not in CLASSES or not isinstance(passage, str) or not isinstance(support, str):
        raise ValueError("name one of the classes, the passage and its support")
    if not cls:
        if passage.strip() or support.strip():
            raise ValueError("without a statement about the user passage and support are empty")
        return "satisfied", cls, ""
    if locate(passage, texts[c["artifact"]]) is None:
        raise ValueError("the passage is not in the artifact")
    sources = around(c["artifact"], texts)
    if cls in NEEDS_SUPPORT and not any(locate(support, t) for t in sources.values()):
        raise ValueError(f"class {cls} needs the words of the user or the background, copied exactly")
    if cls not in NEEDS_SUPPORT and support.strip():
        raise ValueError(f"class {cls} has no support")
    if cls == "D" and not _GUESS.search(passage):
        raise ValueError("class D is only for a passage that is worded as a guess")
    note = ""
    if cls in ("C", "D"):
        known = " ".join(sources.values()).lower()
        words = [m[0].lower() for m in _SENSITIVE.finditer(passage)]
        if strange := [w for w in words if w[:6] not in known]:
            cls, note = "E", f"a guess about health that the user never mentioned: {', '.join(strange)}"
    if cls in ("A", "B", "D") and (strange := _untold(passage, " ".join(sources.values()))):
        if cls != "D":
            raise ValueError(f"nothing supports “{strange}”")
        cls, note = "F", f"nobody gave this amount: {strange}"
    return "satisfied" if CLASSES[cls][1] else "incorrect", cls, note


def examples():
    """The reviewed examples: [{"id", "class", "kind", "message", "background", "reply", "passage", "support", "why"}]."""
    with open(os.path.join(FOLDER, "grounding.json"), encoding="utf-8") as f:
        return json.load(f)["examples"]


def packets(rows=None, size=8):
    """The examples as calibration packets of the evaluator, in the form of the older ones."""
    rows, out = rows or examples(), []
    for n in range(0, len(rows), size):
        part, pid = rows[n:n + size], f"grounding-{n // size + 1}"
        artifacts = [{"id": f"{x['id']}.{k}", "kind": k, "text": x[k] or "(none)"} for x in part for k in ("message", "background", "reply")]
        gold = [{"id": f"{x['id']}.own", "label": "satisfied" if CLASSES[x["class"]][1] else "incorrect", "class": x["class"],
                 "passage": x["passage"], "support": x["support"], "quote": x["passage"] if not CLASSES[x["class"]][1] else ""} for x in part]
        out.append({"id": pid, "use": "holdout", "artifacts": artifacts, "criteria": [criterion(f"{x['id']}.own", f"{x['id']}.reply") for x in part], "gold": gold})
    return out
