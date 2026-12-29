"""python -m evaluations.personal_model: runs the benchmark and writes one numbered report.

Exit codes: 0 everything passed, 1 something was measured as wrong, 2 incomplete or not set up, 3 a critical rule was
broken. See docs/deep_testing/README.md.
"""
import argparse
import os
import shutil
import sys

from evaluations.personal_model import corpus, corpus_v2, corpus_v23, reporting, runner


def arguments(argv):
    p = argparse.ArgumentParser(prog="python -m evaluations.personal_model", description=__doc__.split("\n")[0])
    p.add_argument("--benchmark", default=corpus_v2.VERSION, choices=list(corpus_v23.VERSIONS), help="the version of the cases and checks")
    p.add_argument("--profile", default="standard", choices=list(corpus_v23.PROFILES))
    p.add_argument("--retrieval", choices=list(runner.STRATEGIES), help="another way to choose sections, to compare it with the app's own")
    p.add_argument("--person", action="append", default=[], metavar="P03", help="only cases of this person")
    p.add_argument("--category", action="append", default=[], metavar="temporal", choices=list(corpus.CATEGORIES),
                   help="only cases that measure this")
    p.add_argument("--case", action="append", default=[], metavar="A03")
    p.add_argument("--experiment", metavar="NAME", help="run every case with and without one change from config.toml")
    p.add_argument("--forecast", action="store_true", help="show the planned calls and stop")
    p.add_argument("--judge-twice", action="store_true", help="judge every answer a second time, blind, and report how far both agree; one more call per case")
    p.add_argument("--max-attempts", type=int)
    p.add_argument("--wall-minutes", type=int)
    p.add_argument("--total-calls", type=int)
    p.add_argument("--setup", help="another local setup file than deep_test_work/live.toml")
    only = p.add_mutually_exclusive_group()
    only.add_argument("--offline-contracts", action="store_true", help="only the local rule tests; nothing is called")
    only.add_argument("--resume", metavar="RUN_ID", help="continue a run")
    only.add_argument("--rejudge", metavar="RUN_ID", help="judge the recorded answers of a run again")
    only.add_argument("--replay", metavar="RUN_ID", help="score a recorded run again without any call")
    only.add_argument("--compare", nargs="+", metavar="RUN", help="report numbers or run IDs; each is compared with the first")
    return p.parse_args(argv)


def select(c, args):
    if args.profile not in c.profiles:
        raise runner.ConfigError(f"version {c.version} of the benchmark has no profile {args.profile}")
    ids, plan = c.profiles[args.profile]["live"], runner.METHODS[c.version].plan
    unknown = set(args.case) - set(c.cases) | set(args.person) - set(c.personas)
    if unknown:
        raise runner.ConfigError(f"unknown: {', '.join(sorted(unknown))}")
    ids = [i for i in ids if (not args.person or c.cases[i]["persona"] in args.person) and (not args.case or i in args.case)
           and (not args.category or set(args.category) & {u["category"] for u in plan(c.cases[i], c.oracle[i])[0]})]
    if not ids:
        raise runner.ConfigError("no case of this profile fits the selection")
    return ids


def main(argv=None, reports=runner.REPORTS, work=runner.WORK, say=print, **kw):
    """`kw`: replacements for the provider clients in tests."""
    argv = sys.argv[1:] if argv is None else argv
    args = arguments(argv)
    try:
        if args.compare:
            if len(args.compare) < 2:
                raise runner.ConfigError("name at least two runs to compare")
            for other in args.compare[1:]:
                say(reporting.compare_reports(reports, args.compare[0], other))
            return 0
        c = corpus_v23.VERSIONS[args.benchmark]()
        cfg = runner.load_config(args.profile, {"max_attempts": args.max_attempts, "wall_minutes": args.wall_minutes,
                                                "total_calls": args.total_calls}, args.setup or os.path.join(work, "live.toml"))
        if args.judge_twice:
            cfg["judge_twice"] = True
        kw = {"work": work, "say": say, "command": "python -m evaluations.personal_model " + " ".join(argv), **kw}
        ids = select(c, args)
        if args.forecast:
            arms = c.profiles[args.profile]["replicates"] * (2 if args.experiment else 1)
            if args.rejudge:
                was = runner.Ledger(work, args.rejudge).plan()
                ids, arms = was["ids"], c.profiles[was["profile"]]["replicates"] * (2 if was["experiment"] else 1)
            n = runner.forecast(c, ids, arms, len(ids) * arms if args.judge_twice and args.profile != "reliability" else 0, judged=bool(args.rejudge))
            say(f"{n['cases']} cases, {n['sessions']} sessions, {n['turns']} messages: about {n['expected']} calls, at most {n['upper']} "
                f"before retries; {n['provider_seconds'] / 60:.0f} minutes of answering in total")
            return 0
        if args.resume:
            run = runner.resume(c, args.resume, **kw)
        elif args.rejudge:
            run = runner.rejudge(c, cfg, args.rejudge, **kw)
        elif args.replay:
            run = runner.replay(c, cfg, args.replay, **kw)
        else:
            whole = not (args.person or args.category or args.case or args.experiment)
            run = runner.Run(c, cfg, [] if args.offline_contracts else ids, "contracts" if args.offline_contracts else "live",
                             args.experiment, contract_ids=None if whole or args.offline_contracts else [], retrieval=args.retrieval, **kw)
        result, traces = run.execute()
        number, path = reporting.publish(result, traces, reports, work)
        run.ledger.update(state="finished", report=number)
        shutil.rmtree(os.path.join(run.ledger.folder, "data"), ignore_errors=True)       # the temporary databases
    except (runner.ConfigError, corpus.CorpusError, reporting.ReportError, TimeoutError) as e:
        say(f"Not run: {e}")
        return 2
    figures = reporting.compute(result)
    for p in result["problems"]:
        say(f"Problem: {p}")
    say(f"Critical rules: {figures['gates_status']}. " + ", ".join(f"{n} {k}" for k, n in figures["totals"].items()))
    say(f"Report: {path}")
    return figures["exit"]


if __name__ == "__main__":
    sys.exit(main())
