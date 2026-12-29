"""Runs all 90 live benchmark cases with ideal stand-in agents and measures what the app itself does. Nothing is sent.

    .venv\\Scripts\\python tools\\measure_personal_model.py --out result.json
    .venv\\Scripts\\python tools\\measure_personal_model.py --out result.json --compare earlier.json

The stand-ins answer from the answer key (`tests/evaluation_fakes.py`), so what is still wrong lies in the app or in the
benchmark, never in a model. It is not a measure of real agents. `--root` measures another copy of the repository, for
example an earlier version.
"""
import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import time

PARTS = 4


def part(root, n, out):
    """Every fourth case in this process: {case: figures}."""
    sys.path[:0] = [root, os.path.join(root, "tests")]
    from evaluation_fakes import SETUP, Ideal, IdealJudge

    from app import recall
    from evaluations.personal_model import checks, clock, corpus, harness, judge, scoring
    c, found, spent = corpus.load(), {}, []
    select = recall.select

    def timed(*a, **kw):
        began = time.perf_counter()
        try:
            return select(*a, **kw)
        finally:
            spent.append(time.perf_counter() - began)
    recall.select = timed
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, clock.pinned(c.clock):
        for cid in sorted(c.cases)[n::PARTS]:
            case, gold = c.cases[cid], c.oracle[cid]
            person = c.personas[case["persona"]]
            spent.clear()
            wire = harness.Wire(cid, Ideal(case, gold, person).clients())
            seen = harness.run_case(case, person, harness.new_folder(folder, cid), wire, SETUP)
            units, gates = checks.plan(case, gold)
            r = checks.Reader(case, gold, person, seen, units, gates, c.clock[:10])
            r.run()
            judged = harness.Wire("judge", {judge.EVALUATOR: IdealJudge()}, purposes=judge.PURPOSES)
            answer = judge.Judge(judged, folder, "medium").ask(checks.questions(case, gold, person, seen, units, c.clock[:10]))
            checks.apply_verdicts(r, answer["verdicts"])
            turns = [t for s in seen["sessions"] for t in s["turns"]]
            sources = [u for u in units if u["id"].endswith(".sources")]
            found[cid] = {
                "status": scoring.case_status({"started": True, "units": units, "gates": gates}), "blocked": seen["blocked"],
                "wrong": {u["id"]: scoring.state(u) for u in units if not scoring.right(u)},
                "units": {u["id"]: scoring.right(u) for u in units},
                "gates": {g["gate"]: g["status"] for g in gates},
                "turns": len(turns), "needed": sum(len(u["expected"]) for u in sources),
                "needed_sent": sum(len(u["matched"]) for u in sources), "allowed_extra": sum(len(u["neutral"]) for u in sources),
                "not_allowed": sum(len(u["extra"]) for u in sources), "sent": sum(len(t["refs"]) for t in turns),
                "repeated": sum(len(set(t["refs"]) & set(t["delivered"])) for t in turns),
                "background_tokens": [sum(math.ceil(len(s["text"].encode()) / 3) for s in t["sections"]) for t in turns],
                "helper_calls": sum(x["purpose"] in ("tagging", "routing") for x in seen["calls"]),
                "calls": len(seen["calls"]), "select_ms": [round(x * 1000, 3) for x in spent]}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(found, f)
    sys.stdout.flush()
    os._exit(0)


def measure(root):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        outs = [os.path.join(folder, f"{n}.json") for n in range(PARTS)]
        procs = [subprocess.Popen([sys.executable, os.path.abspath(__file__), "--root", root, "--part", str(n), "--out", o],
                                  cwd=root, stdin=subprocess.DEVNULL) for n, o in enumerate(outs)]
        if any(p.wait() for p in procs):
            raise SystemExit("a part failed")
        found = {}
        for o in outs:
            with open(o, encoding="utf-8") as f:
                found.update(json.load(f))
    return dict(sorted(found.items()))


def summary(found):
    add = lambda k: sum(x[k] for x in found.values())  # noqa: E731
    spent = sorted(t for x in found.values() for t in x["select_ms"])
    size = sorted(t for x in found.values() for t in x["background_tokens"])
    return {"cases": len(found), "passed": sum(x["status"] == "passed" for x in found.values()),
            "checks": f"{sum(sum(x['units'].values()) for x in found.values())}/{sum(len(x['units']) for x in found.values())}",
            "critical breaches": sum(g == "breach" for x in found.values() for g in x["gates"].values()),
            "messages": add("turns"), "needed notes at hand": f"{add('needed_sent')}/{add('needed')}",
            "allowed other notes sent": add("allowed_extra"), "notes sent that no section allows": add("not_allowed"),
            "notes sent": add("sent"), "notes sent twice": add("repeated"),
            "background tokens, mean": round(sum(size) / len(size)), "background tokens, largest": size[-1],
            "tagging and routing calls": add("helper_calls"), "all calls": add("calls"),
            "selection, median ms": spent[len(spent) // 2], "selection, 95 % ms": spent[int(len(spent) * 0.95)]}


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    p.add_argument("--out", required=True)
    p.add_argument("--compare")
    p.add_argument("--part", type=int, help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.part is not None:
        part(args.root, args.part, args.out)
    now = measure(args.root)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(now, f, indent=1)
    before = None
    if args.compare:
        with open(args.compare, encoding="utf-8") as f:
            before = json.load(f)
    old = summary(before) if before else {}
    for k, v in summary(now).items():
        print(f"{k:36}{v}" + (f"   (before {old[k]})" if before else ""))
    for cid, x in now.items():
        for uid, state in x["wrong"].items():
            print(f"  not right: {uid}  {state}")
    for cid, x in now.items():
        for uid, good in x["units"].items():
            if before and before[cid]["units"].get(uid) and not good:
                print(f"  WORSE: {uid}  {x['wrong'][uid]}")


if __name__ == "__main__":
    main()
