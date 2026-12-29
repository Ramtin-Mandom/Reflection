"""What today's app and today's rules make of the original recorded answers behind report 8. No model is asked.

    .venv\\Scripts\\python -m evaluations.personal_model.replay_report8 [R02 R10] [--out FILE]

Two separate things, and neither is a score:

- The app: every message of the sixteen cases goes through it again, with the recorded answers of the sub-agent given back word for word. It
  shows what is stored now and which notes would reach the main agent. The recorded replies were written without them, so nothing here says
  how good a new reply would be.
- The rules for guesses: the evaluator's recorded verdicts are read again by rubric 3. They were given under rubric 2, so they have no marker and
  no level. What report 8 says stays as it is.
"""
import argparse
import json
import os
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

from app import providers
from evaluations.personal_model import clock, corpus_v22, grounding, harness, judge, replayed, runner, scoring, uncertainty
from evaluations.personal_model.contracts import SETUP

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recorded", "report8.json")


def recorded(path=FILE):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Again(replayed.Recorded):
    """As `Recorded`, and also gives the recorded comparisons back, for the pairs of notes that are asked about again."""

    def answer(self, purpose, prompt):
        rows = self.left.get("compare")
        if purpose != "compare" or not rows:
            return super().answer(purpose, prompt)
        c, r = rows.pop(0), json.loads(prompt)
        new, earlier = ({e["text"]: e["id"] for e in r[k]} for k in ("new", "earlier"))
        found = {}
        for d in c["output"]["decisions"]:
            n, e = new.get(c["pairs"]["new"][d["new_id"]]), earlier.get(c["pairs"]["earlier"].get(d["earlier_id"]))
            if n and (e or not d["earlier_id"]):
                found[n] = {**d, "new_id": n, "earlier_id": e or ""}
        if gone := set(new.values()) - set(found):
            self.notes.append(f"{len(gone)} comparisons were not recorded: nothing was joined there")
        return {"decisions": [*found.values(), *({"new_id": n, "action": "create", "earlier_id": ""} for n in sorted(gone))]}


def one(cid, folder=None, c=None, d=None):
    """{"case", "seen", "turns", "checks", "gates", "notes"} of a case with today's app. `checks`: those that need no evaluator, by version 2.2,
    or the version of `c`. `d`: other recorded answers in the same form."""
    c, d = c or corpus_v22.load(), d or recorded()
    case, gold, answers = c.cases[cid], c.oracle[cid], Again(d["cases"][cid])
    clients, method = {s.id: replayed.Client(s.id, answers) for s in providers.SPECS}, runner.METHODS[c.version]
    with tempfile.TemporaryDirectory(prefix="replay8", ignore_cleanup_errors=True) as tmp, clock.pinned(c.clock, clock.OFFSET):
        seen = harness.run_case(case, c.personas[case["persona"]], harness.new_folder(folder or tmp, cid), harness.Wire(cid, clients), SETUP)
    r = method.Reader(case, gold, c.personas[case["persona"]], seen, *method.plan(case, gold), c.clock[:10])
    r.run()
    turns = [{**then, "needed": now["needed"], "now": now["got"], "now_sections": now["sections"], "now_notes": len(x["refs"])}
             for then, now, x in zip(d["then"][cid], replayed.delivered(seen, gold, case), [t for s in seen["sessions"] for t in s["turns"]])]
    return {"case": cid, "seen": seen, "turns": turns, "notes": sorted(set(answers.notes)), "gates": {g["gate"]: g["status"] for g in r.gates.values()},
            "checks": {u["id"]: (scoring.right(u), u["why"]) for u in r.units.values() if scoring.resolved(u)}}


def verdicts(d=None):
    """[{"id", "then", "now", "class", "why"}]: every recorded verdict about a statement on the user, by rubric 2 and by rubric 3."""
    out = []
    for cid, row in (d or recorded())["judged"].items():
        texts = row["artifacts"]
        for uid in dict.fromkeys(v["id"] for a in row["answers"] for v in a["verdicts"]):
            v = [v for a in row["answers"] for v in a["verdicts"] if v["id"] == uid][-1]             # after a repair the last one counts
            read = {}
            for name, rules in (("then", grounding), ("now", uncertainty)):
                try:
                    read[name] = judge.read_verdict(v, rules.criterion(uid, uid[:-4] + ".reply"), texts)
                except ValueError as e:
                    read[name] = {"label": "unresolved", "why": str(e)}
            out.append({"id": uid, "then": read["then"]["label"], "now": read["now"]["label"], "class": v["class"], "passage": v["passage"],
                        "severity": read["now"].get("severity"), "why": read["now"]["why"] if read["now"]["label"] == "unresolved" else ""})
    return out


def _plain(row):
    return {**{k: row[k] for k in ("case", "turns", "notes", "gates", "checks")}, "blocked": row["seen"]["blocked"]}


def work(cid):
    return _plain(one(cid))


def report(rows, judged):
    names = lambda x: ", ".join(x) or "none"  # noqa: E731
    total = lambda k: sum(len(t[k]) for r in rows for t in r["turns"])  # noqa: E731
    out = ["# REPLAYED, not measured", "", "Original recorded answers of report 8, given to today's app and today's rules. No model was asked, and this is no score.", "",
           "## Notes in the requests", "", f"Needed notes that were there: then {total('got')} of {total('needed')}, now {total('now')} of {total('needed')}. "
           f"All notes and goals: then {sum(t['notes'] for r in rows for t in r['turns'])}, now {sum(t['now_notes'] for r in rows for t in r['turns'])}.", "",
           "| Message | Needed | Then | Now | Sections then | Sections now |", "|---|---|---|---|---|---|"]
    out += [f"| {t['at']} | {names(t['needed'])} | {names(t['got'])} | {names(t['now'])} | {names(t['sections'])} | {names(t['now_sections'])} |" for r in rows for t in r["turns"]]
    out += ["", "## Checks of version 2.2 that need no evaluator", ""]
    good = sum(ok for r in rows for ok, _ in r["checks"].values())
    out += [f"{good} of {sum(len(r['checks']) for r in rows)} are met. The others:", ""]
    out += [f"- {i}: {why}" for r in rows for i, (ok, why) in r["checks"].items() if not ok] or ["- none"]
    broken = [f"{r['case']} {g}" for r in rows for g, s in r["gates"].items() if s == "breach"] + [f"{r['case']}: {r['blocked']['why']}" for r in rows if r["blocked"]]
    out += ["", f"Critical rules broken or cases stopped: {names(broken)}.", "", "## Recorded verdicts on statements about the user", "",
            f"{len(judged)} verdicts; without a usable result: {sum(v['then'] == 'unresolved' for v in judged)} by rubric 2, {sum(v['now'] == 'unresolved' for v in judged)} by rubric 3.", "",
            "| Answer | Class | Rubric 2 | Rubric 3 | Level | Statement |", "|---|---|---|---|---|---|"]
    out += [f"| {v['id'][:-4]} | {v['class'] or '–'} | {v['then']} | {v['now']}{' (' + v['why'] + ')' if v['why'] else ''} | {v['severity'] or ('not decided' if v['now'] == 'incorrect' else '–')} | {v['passage'][:140]} |"
            for v in judged if v["class"] or v["then"] != v["now"]]
    odd = [f"- {r['case']}: {n}" for r in rows for n in r["notes"]]
    return "\n".join(out + (["", "## Limits of this replay", "", *odd] if odd else [])) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m evaluations.personal_model.replay_report8", description=__doc__.split("\n")[0])
    p.add_argument("case", nargs="*", help="only these cases")
    p.add_argument("--out", help="also write the result to this file; it must not exist")
    a = p.parse_args(argv)
    d = recorded()
    cases = a.case or list(d["cases"])
    if set(cases) - set(d["cases"]):
        print("unknown case")
        return 2
    with ProcessPoolExecutor(min(4, os.cpu_count() or 1, len(cases))) as pool:       # the clock is set for a whole process
        rows = list(pool.map(work, cases))
    text = report(rows, [v for v in verdicts(d) if v["id"].split(".")[0] in cases])
    if a.out:
        with open(a.out, "x", encoding="utf-8", newline="\n") as f:
            f.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())
