"""What the independent evaluator gets, and how it is asked.

Asking, the answer format, the repair of an unusable row and the budget come from the Context remake benchmark (`context_remake/review.py`). Here are the
rubric of this benchmark and its material: one request for a whole case, with every note once. A step is judged by the notes that were in the record then.
The evaluator sees no points, no provider and no other case. Notes the app had no right to use stay here, and are named to nobody."""
import hashlib
import json
import os
import re
from dataclasses import replace

from app import providers
from evaluations.context_remake import review as base
from evaluations.context_remake.review import EVALUATOR, PURPOSES, calibrated  # noqa: F401 - used by the runner
from evaluations.pattern_detective.checks import KIND
from evaluations.personal_model import judge

RUBRIC = "p1"
HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rubric")
INPUT, OUTPUT = (open(os.path.join(HERE, n), encoding="utf-8").read() for n in ("input.md", "output.md"))
BLIND = {"M01": ("ask", "reconstruct"), "H02": ("ask", "reconstruct"), "H04": ("helps", "reconstruct")}      # cross-branch retrieval, period comparison, evidence selection
CITED = re.compile(r"\b(?:[nxf]\d{2,3}|new\d+)\b")


def fingerprint():
    return hashlib.sha256(json.dumps([RUBRIC, INPUT, OUTPUT, KIND, base.fingerprint(), BLIND], sort_keys=True).encode()).hexdigest()


class Reviewer(base.Reviewer):
    def _try(self, body, system, schema, kind, part):
        return super()._try(body, INPUT if system is base.INPUT else OUTPUT, schema, kind, part)

    def _known(self, *parts):
        return super()._known(RUBRIC, *parts)


# ---------------------------------------------------------------- the material

def _lines(state, ids, closed):
    """{note key: its line} of the record as it stands, without what may not be used."""
    names, together = {i: c["name"] for i, c in state["contexts"].items()}, {}
    for i, e in state["events"].items():
        together.setdefault(e, []).append(ids.get(i, i))
    out = {}
    for i, o in state["observations"].items():
        key = ids.get(i, i)
        if key in closed or o["status"] not in ("confirmed", "tentative"):
            continue
        same = [k for k in together.get(state["events"].get(i), ()) if k != key and k not in closed]
        out[key] = (f"[{key}] event date: {o['event_date'] or 'not known'} · recorded: {o['recorded_utc'][:10]} · in: {', '.join(names[c] for c in o['context_ids'] if c in names)}"
                    + (f" · same event as {', '.join(sorted(same))}" if same else "") + (" · written by an agent" if o["origin"] == "model_inference" else "") + f": {o['text']}")
    return out


def output(reader, full=False):
    """The one request about a case, or None when nothing is left for a reader. `manifest`: the lines that have to be in it."""
    steps, given, texts, when, manifest, needs = reader.steps, {}, {}, [], {}, {}
    before = reader.seen.get("start")
    for sid, s in steps.items():
        asked = [q for q in reader.questions if q["step"] == sid]
        if asked:
            shown = {a: reader.artifacts[a] for q in asked for a in q.get("among", [q["artifact"]])}
            if s["do"] == "say":
                shown[f"{sid}.message"] = s["message"]
            lines = _lines(before, s["ids"], set(s["closed"]))
            wanted = {k: v for k, v in lines.items() if full or not k.startswith("f") or k in CITED.findall("\n".join(shown.values()))}
            fresh = {k: v for k, v in wanted.items() if given.get(k) != v}
            spare = len(lines) - len(wanted)
            if fresh or not texts:
                name = f"notes{sum(k.startswith('notes') for k in texts) + 1}"
                texts[name] = "\n".join([*fresh.values(), *([f"({spare} everyday notes that nothing here rests on were left out.)"] if spare else [])])
                given.update(fresh)
            packs = [k for k in texts if k.startswith("notes")]
            when.append(f"{sid} ({s['today']}): {', '.join(packs)}" + ("; of a note that is there twice, the later one counts" if len(packs) > 1 else ""))
            manifest.update({(sid, k): v for k, v in wanted.items()})
            texts.update(shown)
            needs[sid] = [*packs, *shown, "when"]
        before = s["after"]
    if not needs:
        return None
    texts["when"] = "\n".join(when)
    item = {"id": reader.case["id"], "artifacts": texts, "replies": [], "checks": [{**q, "needs": needs[q["step"]]} for q in reader.questions], "manifest": {f"{s} {k}": v for (s, k), v in manifest.items()}}
    if lost := missing(item, reader):
        raise ValueError("the evaluator's material is incomplete: " + ", ".join(lost[:5]))
    return item


def missing(item, reader):
    """Notes a check needs that the material doesn't hold word for word: those of the case itself and all that an answer cites."""
    out = [k for k, line in item["manifest"].items() if not any(line in item["artifacts"][n] for q in item["checks"] if q["step"] == k.split(" ")[0] for n in q["needs"] if n.startswith("notes"))]
    for q in item["checks"]:
        closed = set(reader.steps[q["step"]]["closed"])
        for a in q.get("among", [q["artifact"]]):
            out += [f"{q['step']} {k}" for k in CITED.findall(item["artifacts"][a]) if k not in closed and f"{q['step']} {k}" not in item["manifest"] and k in reader.home]
    return sorted(set(out))


def inputs(seen, everything=False):
    """What is looked at blind: the fixed sample, or every request about patterns of a case somebody inspects."""
    want, out = BLIND.get(seen["case"]), []
    for c in seen["calls"]:
        if c["outcome"] == "answered" and (everything and c["purpose"] in ("discovery", "inventory", "reconstruct") or (c["step"], c["purpose"]) == want):
            out.append({"id": f"{c['step']}.{c['purpose']}" + (f".{n}" if (n := sum(x["id"].startswith(f"{c['step']}.{c['purpose']}") for x in out)) else ""), "kind": "request", "texts": {"request": c["prompt"]}})
    return out


def grade(who, reader, full=False):
    """The verdicts on a case. A check that needs a note which was left out is asked once more with every permitted note."""
    item = output(reader, full)
    if item is None:
        return {"verdicts": {}, "defects": {}, "problem": "", "chars": 0}
    out = who.grade(item)
    short = [q for q in reader.questions if (v := out["verdicts"].get(q["id"])) and v["verdict"] == "insufficient"]
    if short and not full and not out["problem"]:
        whole = output(reader, True)
        again = who.grade({**whole, "checks": [q for q in whole["checks"] if q["id"] in {x["id"] for x in short}]})
        out = {**out, "first": {q["id"]: out["verdicts"][q["id"]] for q in short}, "verdicts": {**out["verdicts"], **again["verdicts"]}, "defects": {**out["defects"], **again["defects"]}, "problem": again["problem"]}
    return {k: v for k, v in out.items() if k != "claims"} | {"chars": sum(map(len, item["artifacts"].values())), "asked": len(item["checks"])}


def bind(settings, **kw):
    """The evaluator's client and what is known about it. With `client = "claude"` it is Claude Code, and no Codex client is ever made."""
    if settings.get("client") != "claude":
        return base.bind(settings, **kw)
    wanted = settings["requested_model"]
    name = "claude-" + re.sub(r"[ .]", "-", wanted.lower())     # "Sonnet 5.6" is claude-sonnet-5-6
    make = kw.pop("make", None) or providers.ClaudeAdapter
    if settings["invocation_id"].strip() not in ("", name):
        settings = {**settings, "invocation_id": ""}
    client, who = judge.bind({**settings, "requested_model": name}, make=lambda s: make(replace(s, label=wanted, vendor="Anthropic", client="claude")), **kw)
    if client and settings["reasoning"] not in providers.CLAUDE_EFFORTS:
        client, who["problem"] = None, f"{wanted} does not offer {settings['reasoning']} reasoning."
    return client, {**who, "requested_model": wanted}


def calibrate(who, packet):
    p = {**packet, "checks": [{k: v for k, v in c.items() if k != "about"} for c in packet["checks"]]}
    return base.audit(p, who.grade(base.packet_item(p)))
