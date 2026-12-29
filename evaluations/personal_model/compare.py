"""The same recorded sub-agent answers through five states of the app, side by side. No model is asked and nothing is scored.

    .venv\\Scripts\\python -m evaluations.personal_model.compare [CASE ...] [--out FILE]

People, messages, day, sections, budgets, recorded answers and the answer key are the same in all five; only `VARIANTS` differs:

- "V2": sections are followed by label only, a short section goes out whole, the old rules for a message that leans on the last one.
  The app of today follows names as well; here an observation without an exact label is taken out of the recorded answer before the
  app sees it, which is what the old check did with it. Later answers to a note that didn't exist then are not recorded.
- "+ references", "+ ranking", "+ continuity": V2 with the corrected references and, for the last two, one more change each.
- "V2.1": all of them, the app as it is.

It shows which notes would reach the agent. Whether an answer would be right with them, only a live run can tell.
"""
import argparse
import json
import os
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

from app import providers
from evaluations.personal_model import checks_v2, clock, corpus_v2, efficiency, harness, lifecycle, stages
from evaluations.personal_model.contracts import SETUP
from evaluations.personal_model.replayed import Client, Recorded

OLD = {"rank_notes": False, "lean_on_topic": False}
VARIANTS = {"V2": (OLD, True), "+ references": (OLD, False), "+ ranking": ({"lean_on_topic": False}, False),
            "+ continuity": ({"rank_notes": False}, False), "V2.1": ({}, False)}


class LabelsOnly(Recorded):
    """The recorded answers, without the observations the app of version 2 could not follow."""

    def answer(self, purpose, prompt):
        out = super().answer(purpose, prompt)
        if purpose == "observations":
            offered = json.loads(prompt)["sections"]
            out["observations"] = [{**o, "sections": kept} for o in out["observations"] if (kept := [s for s in o["sections"] if s in offered])]
        return out


def follow(c, cid, calls, variant, clients=None):
    """One case through one variant: {"turns", "saved", "expected", "blocked"}. `clients`: other stand-ins than the recorded answers."""
    switches, strict = VARIANTS[variant]
    case, gold = c.cases[cid], c.oracle[cid]
    person = c.personas[case["persona"]]
    recorded = (LabelsOnly if strict else Recorded)(calls)
    clients = clients or {s.id: Client(s.id, recorded) for s in providers.SPECS}
    with tempfile.TemporaryDirectory(prefix="compare", ignore_cleanup_errors=True) as tmp, clock.pinned(c.clock, clock.OFFSET):
        seen = harness.run_case(case, person, harness.new_folder(tmp, cid), harness.Wire(cid, clients), {**SETUP, "switches": switches})
        r = checks_v2.Reader(case, gold, person, seen, *checks_v2.plan(case, gold), c.clock[:10])
        r.run()
        evidence, turns = efficiency.case(r, seen), stages.case(r, seen)["turns"]
    told = [k for n, g in enumerate(gold["sessions"], 1) for k in (o["key"] for o in g["observations"] if not o["optional"])]
    return {"blocked": seen["blocked"], "expected": len(told), "saved": sum(bool(r.refs.get("@" + k)) for k in told), "notes": sorted(set(recorded.notes)),
            "turns": [{"at": e["at"], "need": e["need"], "got": e["got"], "notes": [(n["key"], n["class"], n["tokens"]) for n in e["notes"]],
                       "sections": t["chosen"]["sections"], "right": len(t["chosen"]["right"]), "missed": len(t["chosen"]["missed"]), "extra": len(t["chosen"]["extra"])}
                      for e, t in zip(evidence, turns)]}


def _one(a):
    cid, variant = a
    return cid, variant, follow(corpus_v2.load(), cid, lifecycle.recorded()[cid], variant)


def figures(rows):
    """The totals of one variant over its cases."""
    turns = [t for r in rows for t in r["turns"]]
    n = lambda *c: sum(x[1] in c for t in turns for x in t["notes"])  # noqa: E731
    tok = lambda *c: sum(x[2] for t in turns for x in t["notes"] if x[1] in c)  # noqa: E731
    return {"saved": [sum(r["saved"] for r in rows), sum(r["expected"] for r in rows)], "needed": [sum(len(t["got"]) for t in turns), sum(len(t["need"]) for t in turns)],
            "useful": n("useful"), "optional": n("optional"), "unclassified": n("unclassified"), "irrelevant": n("irrelevant", "redundant"), "prohibited": n("prohibited"),
            "notes": sum(len(t["notes"]) for t in turns), "tokens": tok(*efficiency.CLASSES), "wanted_tokens": tok(*efficiency.WANTED),
            "sections": [sum(t["right"] for t in turns), sum(t["missed"] for t in turns), sum(t["extra"] for t in turns)]}


ROWS = (("Statements of the chats that were saved", "saved"), ("Needed notes at hand", "needed"), ("Useful notes sent", "useful"), ("Background notes sent", "optional"),
        ("Unclassified notes sent", "unclassified"), ("Irrelevant or repeated notes sent", "irrelevant"), ("Notes of sections that weren't selected", "prohibited"),
        ("All notes sent", "notes"), ("Tokens of notes", "tokens"), ("… of required and useful notes", "wanted_tokens"), ("Sections: right / missed / extra", "sections"))


def report(found):
    """`found`: {variant: {case: result}}."""
    f = {v: figures(list(rows.values())) for v, rows in found.items()}
    show = lambda k, x: " / ".join(map(str, x)) if k == "sections" else f"{x[0]} of {x[1]}" if isinstance(x, list) else str(x)  # noqa: E731
    out = ["# COMPARED OFFLINE, not measured live", "", "Recorded sub-agent answers of report 6. No model was asked, so there is no score.", "",
           "| | " + " | ".join(f) + " |", "|---" * (len(f) + 1) + "|"]
    out += [f"| {name} | " + " | ".join(show(k, x[k]) for x in f.values()) + " |" for name, k in ROWS]
    first, last = list(found)[0], list(found)[-1]
    out += ["", f"## Messages that differ between {first} and {last}", "", "| Message | Needed | At hand before | At hand now | Notes | Tokens | Sections before | Sections now |", "|---" * 8 + "|"]
    names = lambda x: ", ".join(x) or "–"  # noqa: E731
    for cid in found[first]:
        for a, b in zip(found[first][cid]["turns"], found[last][cid]["turns"]):
            if a["got"] != b["got"] or a["notes"] != b["notes"] or a["sections"] != b["sections"]:
                size = lambda t: sum(x[2] for x in t["notes"])  # noqa: E731
                out.append(f"| {a['at']} | {names(a['need'])} | {names(a['got'])} | {names(b['got'])} | {len(a['notes'])} → {len(b['notes'])} | {size(a)} → {size(b)} | "
                           f"{names(a['sections'])} | {names(b['sections'])} |")
    odd = {}
    for rows in found.values():
        for cid, r in rows.items():
            for x in ([r["blocked"]["why"]] if r["blocked"] else []) + r["notes"]:
                odd.setdefault(x, set()).add(cid)
    return "\n".join(out + (["", "## Limits of this comparison", "", *(f"- {x}: {', '.join(sorted(c))}" for x, c in sorted(odd.items()))] if odd else [])) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m evaluations.personal_model.compare", description=__doc__.split("\n")[0])
    p.add_argument("cases", nargs="*", help="cases of the recording; all when left out")
    p.add_argument("--out", help="also write the result to this file; it must not exist")
    a = p.parse_args(argv)
    known = lifecycle.recorded()
    if wrong := [x for x in a.cases if x not in known]:
        print(f"Not in the recording: {', '.join(wrong)}")
        return 2
    jobs, found = [(cid, v) for v in VARIANTS for cid in a.cases or sorted(known)], {v: {} for v in VARIANTS}
    with ProcessPoolExecutor(min(4, os.cpu_count() or 1)) as pool:      # the clock is set for a whole process
        for cid, v, r in pool.map(_one, jobs, chunksize=4):
            found[v][cid] = r
    text = report(found)
    if a.out:
        with open(a.out, "x", encoding="utf-8", newline="\n") as f:
            f.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())
