"""`.venv\\Scripts\\python -m evaluations.group_b [--arms tree,links] [--depths normal] [--cases a,b] [--out report.json]`. Offline."""
import argparse
import json
import sys

from evaluations.group_b import VERSION
from evaluations.group_b.cases import CASES
from evaluations.group_b.run import ABOUT, ARMS, run


def lines(summaries, failed):
    out = [f"{VERSION}: {len(CASES)} cases, simulated agents, nothing sent. Times are of this computer, without any provider.", ""]
    out.append(f"{'':16}{'evidence':>12}{'forbidden':>11}{'irrelevant':>12}{'wrong person':>14}{'asked back':>12}{'needlessly':>12}{'calls':>7}{'menus':>7}{'tokens':>8}{'median s':>10}{'95% s':>8}")
    for (arm, depth), s in summaries.items():
        rate = f"{s['found']}/{s['needed']} {100 * s['found'] // max(1, s['needed'])}%"
        out.append(f"{arm + ' ' + depth:16}{rate:>12}{s['forbidden']:>11}{s['irrelevant']:>12}{s['wrong_person']:>14}{str(s['asked_back_rightly']) + '/' + str(s['should_ask']):>12}"
                   f"{s['asked_back_needlessly']:>12}{s['calls']:>7}{s['helper_tokens']:>7.0f}{s['tokens']:>8.0f}{s['seconds'][0]:>10.3f}{s['seconds'][1]:>8.3f}")
    out.append("")
    for (arm, depth), s in summaries.items():
        broken = {k: v for k, v in s["gates"].items() if v} | ({"closed_namesake_changes": s["closed_namesake_changes"]} if s["closed_namesake_changes"] else {})
        out.append(f"{arm} {depth} ({ABOUT[arm]}): " + ("no violation" if not broken else f"VIOLATIONS {broken}")
                   + (f". First missed at: {s['first_miss']}" if s["first_miss"] else "") + f". Connections used: {s['expansions']}, timeouts: {s['timeouts']}")
        out += [f"    open: {x}" for x in s["open"]]
    return out + [f"BROKEN {x}" for x in failed]


def main():
    ap = argparse.ArgumentParser(prog="evaluations.group_b", description=__doc__)
    pick = lambda text: [x.strip() for x in text.split(",") if x.strip()]  # noqa: E731
    ap.add_argument("--arms", type=pick, default=list(ARMS))
    ap.add_argument("--depths", type=pick, default=["normal", "deep"])
    ap.add_argument("--cases", type=pick, default=None)
    ap.add_argument("--out")
    a = ap.parse_args()
    if set(a.arms) - set(ARMS) or set(a.depths) - {"normal", "deep"} or set(a.cases or ()) - set(CASES):
        ap.error("unknown arm, depth or case")
    summaries, failed = run(a.arms, a.depths, a.cases)
    print("\n".join(lines(summaries, failed)))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump({"version": VERSION, "agents": "simulated", "failed": failed, "results": {f"{x}/{d}": s for (x, d), s in summaries.items()}}, f, indent=1)
    return 1 if failed or any(any(s["gates"].values()) or s["closed_namesake_changes"] for s in summaries.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
