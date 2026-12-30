"""python -m evaluations.context_remake: checks what the Context remake gives its agents and what they make of it.

Without --live nothing is sent: it shows which cases would run and how many calls they need. Exit codes: 0 everything held, 1 something
was measured as wrong, 2 incomplete or not set up, 3 a critical rule was broken. See docs/deep_testing/context_remake.md.
"""
import argparse
import os
import shutil
import sys

from evaluations.context_remake import contracts, corpus, replay, reporting, retrieval_only, runner, scoring
from evaluations.personal_model.reporting import ReportError


def arguments(argv):
    p = argparse.ArgumentParser(prog="python -m evaluations.context_remake", description=__doc__.split("\n")[0])
    p.add_argument("--profile", default="standard", choices=("smoke", "standard", "compare", "holdout", "reliability", "retrieval"))
    p.add_argument("--arms", help="configurations, e.g. people,links (default: what the profile says)")
    p.add_argument("--depths", help="normal, deep or both, separated by a comma")
    p.add_argument("--case", action="append", default=[], metavar="C05b", help="only this case")
    p.add_argument("--strategies", help="only for the retrieval profile: staged, compact, local or names, separated by a comma (default: the first three)")
    p.add_argument("--all-cases", action="store_true", help="only for the retrieval profile: every development case it can measure instead of the ten")
    p.add_argument("--repeats", type=int, default=1, help="only for the retrieval profile: how often the sub-agent is asked the same")
    p.add_argument("--full-review", action="store_true", help="the comprehensive evaluation: also review every input blind, and give the evaluator everything the agents had")
    p.add_argument("--inspect", action="append", default=[], metavar="C06a", help="also review every input of this case")
    p.add_argument("--evaluator-calls", type=int, help="pause the run after so many calls of the evaluator")
    p.add_argument("--evaluator-tokens", type=int, help="pause the run after so many tokens of the evaluator")
    p.add_argument("--judge-twice", action="store_true", help="grade every output a second time, independently, and report how far both agree")
    p.add_argument("--max-attempts", type=int)
    p.add_argument("--wall-minutes", type=int)
    p.add_argument("--setup", help="another local setup file than deep_test_work/live.toml")
    p.add_argument("--live", action="store_true", help="really call the configured models")
    only = p.add_mutually_exclusive_group()
    only.add_argument("--forecast", action="store_true", help="show the planned calls and stop, also with --live")
    only.add_argument("--offline", action="store_true", help="the local rules and scripted faults; nothing is called and nothing scored")
    only.add_argument("--resume", metavar="RUN_ID", help="continue a run that was interrupted")
    only.add_argument("--rejudge", metavar="RUN_ID", help="judge the recorded answers of a run again; calls the evaluator only")
    only.add_argument("--replay", metavar="RUN_ID", help="put a recorded run through the evaluation once more with its recorded verdicts; nothing is called")
    only.add_argument("--compare", nargs=2, metavar=("RUN_A", "RUN_B"), help="report numbers or run IDs; reads the reports only")
    return p.parse_args(argv)


def _split(value):
    return tuple(x.strip() for x in value.split(",") if x.strip()) if value else None


def main(argv=None, reports=runner.REPORTS, work=runner.WORK, say=print, folder=corpus.HERE, **kw):
    """`kw`: replacements for the provider clients in tests."""
    argv = sys.argv[1:] if argv is None else argv
    a = arguments(argv)
    try:
        if a.profile == retrieval_only.PROFILE and not a.offline:
            only = {k: kw[k] for k in ("client", "now") if k in kw}                     # no way in for an evaluator
            return retrieval_only.main(a, _split, {"max_attempts": a.max_attempts, "wall_minutes": a.wall_minutes}, work, reports, say, folder, lambda: contracts.main(lambda line: None),
                                       "python -m evaluations.context_remake " + " ".join(argv), **only)
        if a.strategies or a.all_cases or a.repeats != 1:
            raise runner.ConfigError("--strategies, --all-cases and --repeats belong to --profile retrieval")
        if a.compare:
            say(reporting.compare(*a.compare, reports))
            return 0
        if a.offline:
            return contracts.main(say)
        if a.replay:
            return replay.main(a.replay, work, reports, say, a.full_review, folder)
        limits = {"max_attempts": a.max_attempts, "wall_minutes": a.wall_minutes, "evaluator_calls": a.evaluator_calls, "evaluator_tokens": a.evaluator_tokens}
        old = runner.Ledger(work, a.resume or a.rejudge).plan() if a.resume or a.rejudge else None
        profile = old["profile"] if old else a.profile
        cfg = runner.load_config(profile, limits, a.setup or os.path.join(work, "live.toml"), a.full_review, a.inspect)
        if a.resume and (a.full_review or a.inspect):
            raise runner.ConfigError("a run keeps the evaluation it was started with; use --rejudge for another one")
        if a.resume and "evaluator_calls" not in old["config"]:
            raise runner.ConfigError("that run was started with an earlier version of the benchmark; --rejudge can use its answers")
        if a.resume or a.rejudge:
            c, planned, twice = corpus.load(folder, holdout=old["sealed"]), [x for x in old["planned"] if a.resume or not a.case or x["case"] in a.case], old["twice"] if a.resume else a.judge_twice
            cfg = runner.raised(old["config"], limits) if a.resume else cfg
        else:
            c, twice = corpus.load(folder, holdout=a.profile == "holdout"), a.judge_twice or a.profile == "reliability"
            planned = runner.instances(a.profile, c.cases, _split(a.arms), _split(a.depths), a.case)
        if unknown := set(a.inspect) - {x["case"] for x in planned}:
            raise runner.ConfigError("not among the cases of this run: " + ", ".join(sorted(unknown)))
        for line in runner.describe(c, cfg, planned, twice, bool(a.rejudge)):
            say(line)
        if a.forecast or not a.live:
            say("Nothing was sent. Add --live to run this." if not a.live else "Nothing was sent.")
            return 0
        kw = {"work": work, "say": say, "command": "python -m evaluations.context_remake " + " ".join(argv), **kw}
        run = runner.resume(a.resume, limits=limits, **kw) if a.resume else runner.rejudge(cfg, a.rejudge, a.judge_twice, only=a.case, **kw) if a.rejudge else runner.Run(c, cfg, planned, twice=twice, **kw)
        say("The local rules come first.")
        if contracts.main(lambda line: None):
            say("Not run: a local rule doesn't hold. See --offline.")
            return 2
        say(f"Run {run.id}")
        result = run.execute()
        if not result["final"]:                                 # nothing is published yet: the run can still be continued
            for p in result["problems"]:
                say(f"Problem: {p}")
            say(reporting.spent(result["usage"]))
            say(f"Not finished. Continue with --live --resume {run.id}")
            return 2
        number, path = reporting.publish(result, reports, work)
        run.ledger.update(state="finished", report=number)
        shutil.rmtree(os.path.join(run.ledger.folder, "data"), ignore_errors=True)        # the working folders of the calls
    except (runner.ConfigError, corpus.CorpusError, ReportError, TimeoutError, ValueError) as e:
        say(f"Not run: {e}")
        return 2
    for p in result["problems"]:
        say(f"Problem: {p}")
    s = scoring.summary(result["cases"])
    say(f"{reporting.points(s['low'], s['high'])} of 100. Critical rules: " + ", ".join(f"{sum(v == k for v in s['gates'].values())} {k}" for k in ("passed", "failed", "unknown")) + ".")
    say(reporting.spent(result["usage"]))
    say(f"Report: {path}")
    return scoring.outcome(result["cases"], result["problems"])


if __name__ == "__main__":
    sys.exit(main())
