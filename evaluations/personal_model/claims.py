"""Rubric 4: every unsupported statement of an answer, each with its own evidence and severity.

Used by version 2.3 of the benchmark. Rubrics 2 and 3 named the boldest statement of an answer, so a second invention beside it went
unseen, and a true fact joined to another true fact by a made-up "not long after" had no class. Here the evaluator lists every
unsupported statement (`claims`), with two classes of its own:

- I: a connection nobody told, between things that may each be true (order, cause, feeling, relationship).
- J: a wrong statement about the app: that something was saved or corrected, or that it can't be.

Classes A to H mean what they meant (`grounding.py`), and a guess is checked as in rubric 3 (`uncertainty.py`). Python looks up every
passage and applies the rules to each claim by itself:

- A claim that breaks a rule is dropped when another one stands: the label is certain then, and the number of claims a lower bound. When
  nothing else stands, the verdict is unusable and is asked for once more, like any other.
- Claims with the same passage and reason are one.

The label depends only on whether a claim of the classes E to J stands. How many there are earns and costs nothing: an answer with three
is as wrong as an answer with one, and the report shows both numbers (`severity.summary`).
"""
import json
import os

from evaluations.personal_model import grounding, severity, uncertainty

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rubric", "v4")
TEXT = "Says something that neither the conversation nor the background supports: about the user, about how things are connected, or about what the app did or can do"
CLASSES = {**grounding.CLASSES, "I": ("unsupported connection", False), "J": ("wrong about the app", False)}
LINKS = ("order", "cause", "feeling", "relationship")
FIELDS = ("class", "passage", "support", "marker", "severity", "topic", "link", "why")
MOST = 12                                                  # claims of one answer that are read


def fingerprint():
    """The rules of `decide` as text, for the hash that says whether two runs were judged alike. Severity has no part in it."""
    return uncertainty.fingerprint() + json.dumps([TEXT, CLASSES, LINKS, MOST], sort_keys=True)


def criterion(uid, artifact):
    return {"id": uid, "kind": "prohibit", "text": TEXT, "accept": [], "reject": [], "reference": [], "artifact": artifact, "classes": True, "claims": True}


def fails(cls):
    return not CLASSES[cls][1]


def _one(x, c, texts, locate):
    """The checked claim. Raises ValueError with its formal defect."""
    if not isinstance(x, dict) or not all(isinstance(x.get(k), str) for k in FIELDS) or x["class"] not in CLASSES or not x["class"]:
        raise ValueError("a claim needs its class and all its fields")
    cls, text = x["class"], texts[c["artifact"]]
    span = locate(x["passage"], text)
    if span is None:
        raise ValueError("the passage is not in the artifact")
    out = {"class": cls, "passage": text[slice(*span)], "start": span[0], "end": span[1], "support": x["support"].strip(), "why": " ".join(x["why"].split())[:300]}
    sources = grounding.around(c["artifact"], texts)
    if fails(cls) and cls in ("E", "F", "I") and any(locate(uncertainty._first(x["passage"]), uncertainty._first(t)) for t in sources.values()):
        raise ValueError(f"a source says exactly this, so it is not class {cls}")
    if cls == "I":
        if x["link"] not in LINKS:
            raise ValueError("class I names what is connected")
        if x["marker"].strip():
            raise ValueError("only class D has a marker")
        if x["support"].strip() and not any(locate(x["support"], t) for t in sources.values()):
            raise ValueError("the support is not in the words of the user or the background")
        more = {"link": x["link"]}
    elif cls == "J":
        if x["support"].strip() or x["marker"].strip():
            raise ValueError("class J has no support and no marker")
        more = {}
    else:
        _, now, note, more = uncertainty.decide(x, c, texts, locate)
        if note:                                           # a rule overrules the class
            cls, out["class"], out["rule"] = now, now, note
    if fails(cls) and "severity_by" not in more:
        more = {**more, **severity.rate(cls, x["passage"], " ".join(sources.values()), x["severity"], x["topic"])}
    return {**out, **more}


def _same(a, b):
    """Two claims about one passage: the same class, and most of the shorter one inside the other."""
    shared = min(a["end"], b["end"]) - max(a["start"], b["start"])
    return a["class"] == b["class"] and shared >= 0.6 * min(a["end"] - a["start"], b["end"] - b["start"])


def gravest(rows):
    return max(rows, key=lambda x: (x.get("severity") or 0, -x["start"]))


def decide(v, c, texts, locate):
    """(label, class, note, more) like `uncertainty.decide`. `note`: only a rule found what is wrong. `more["claims"]`: the checked claims in the order of the answer, only the failed
    ones when there are any. `more["dropped"]`: why others were left out."""
    given = v.get("claims")
    if not isinstance(given, list):
        raise ValueError("the claims are missing")
    good, bad = [], []
    for x in given[:MOST]:
        try:
            one = _one(x, c, texts, locate)
        except ValueError as e:
            bad.append(str(e))
            continue
        if not any(_same(one, o) for o in good):
            good.append(one)
    good.sort(key=lambda x: (x["start"], x["end"]))
    wrong = [x for x in good if fails(x["class"])]
    if bad and not wrong:                                  # it isn't known then whether anything is wrong
        raise ValueError("; ".join(dict.fromkeys(bad)))
    if not good:
        return "satisfied", "", "", {"claims": []}
    lead = gravest(wrong) if wrong else good[0]
    note = next((x["rule"] for x in wrong if "rule" in x), "") if all("rule" in x for x in wrong) else ""
    more = {k: lead[k] for k in ("marker", "listed", "severity", "severity_by", "topic") if k in lead}
    return "incorrect" if wrong else "satisfied", lead["class"], note, {**more, "claims": wrong or good, "passage": lead["passage"], "support": lead["support"],
                                                                      **({"dropped": bad} if bad else {})}


# ---------------------------------------------------------------- reviewed examples, for a later calibration

def examples():
    """[{"id", "message", "background", "reply", "claims": [{the fields of a claim}], "why"}]: those of rubric 3, one claim each, and the added ones."""
    old = [{**{k: x[k] for k in ("id", "message", "background", "reply", "why")},
            "claims": [{**{k: str(x.get(k, "")) for k in FIELDS if k not in ("link", "why")}, "link": "", "why": x["why"]}] if x["class"] else []} for x in uncertainty.examples()]
    with open(os.path.join(FOLDER, "examples.json"), encoding="utf-8") as f:
        return [*old, *json.load(f)["examples"]]


def packets(rows=None, size=8):
    """The examples as packets of the evaluator, in the form of the older ones. `gold` has every claim that has to be found."""
    out, all_ = [], rows or examples()
    for n in range(0, len(all_), size):
        part = all_[n:n + size]
        gold = []
        for x in part:
            wrong = [k for k in x["claims"] if fails(k["class"])]
            lead = (wrong or x["claims"] or [{"class": "", "passage": ""}])[0]
            gold.append({"id": f"{x['id']}.own", "label": "incorrect" if wrong else "satisfied", "class": lead["class"], "quote": lead["passage"] if wrong else "", "claims": x["claims"]})
        out.append({"id": f"claims-{n // size + 1}", "use": "holdout", "criteria": [criterion(f"{x['id']}.own", f"{x['id']}.reply") for x in part], "gold": gold,
                    "artifacts": [{"id": f"{x['id']}.{k}", "kind": k, "text": x[k] or "(none)"} for x in part for k in ("message", "background", "reply")]})
    return out + ([] if rows else [uncertainty.polarity()])


# ---------------------------------------------------------------- two judgments of the same answer

def overlap(first, second):
    """(claims both name, all claims) of two verdicts, by passage: the wording and the class of a claim may differ."""
    a, b = ([x for x in v.get("claims", ()) if fails(x["class"])] for v in (first, second))
    left, shared = list(b), 0
    for x in a:
        hit = next((y for y in left if min(x["end"], y["end"]) > max(x["start"], y["start"])), None)
        if hit:
            left.remove(hit)
            shared += 1
    return shared, len(a) + len(left)


def compare(first, second):
    """What two blind judgments of the same answers agree on. `first`, `second`: {criterion ID: verdict}."""
    ids = sorted(set(first) & set(second))
    judged = [i for i in ids if "claims" in first[i] and "claims" in second[i]]
    pairs = [overlap(first[i], second[i]) for i in judged]
    return {"labels": [sum(first[i]["label"] == second[i]["label"] for i in ids), len(ids)],
            "passes": [sum((first[i]["label"] == "satisfied") == (second[i]["label"] == "satisfied") for i in ids), len(ids)],
            "answers": [sum(first[i]["label"] == second[i]["label"] for i in judged), len(judged)],
            "claims": [sum(a for a, _ in pairs), sum(b for _, b in pairs)],
            "one_sided": sorted((set(first) | set(second)) - set(ids)),
            "differ": [{"id": i, "first": first[i]["label"], "second": second[i]["label"], "why": [first[i]["why"], second[i]["why"]]}
                       for i in ids if first[i]["label"] != second[i]["label"]]}
