"""python -m evaluations.pattern_detective: checks whether Pattern Detective finds what recurs, keeps the exceptions, and stays silent when it should.

Without --live nothing is sent: it shows which cases would run and what they need. Exit codes: 0 passed, 1 below a floor, 2 incomplete or not set up, 3 a
critical rule was broken. See docs/deep_testing/pattern_detective.md.
"""
import argparse
import os
import shutil
import sys

from evaluations.context_remake.runner import raised
from evaluations.pattern_detective import contracts, corpus, reporting, runner, scoring
from evaluations.personal_model.reporting import ReportError


def arguments(argv):
    p = argparse.ArgumentParser(prog="python -m evaluations.pattern_detective", description=__doc__.split("\n")[0])
    p.add_argument("--profile", default="full", choices=runner.PROFILES)
    p.add_argument("--case", action="append", default=[], metavar="H02", help="only this case, as a diagnosis; may be repeated")
    p.add_argument("--live", action="store_true", help="really call the configured models")
    p.add_argument("--inspect", action="append", default=[], metavar="H02", help="also look blind at every input of this case")
    p.add_argument("--full-review", action="store_true", help="give the evaluator every permitted note instead of those that matter")
    for name, what in (("--max-attempts", "calls of the whole run"), ("--evaluator-calls", "calls of the evaluator"), ("--evaluator-tokens", "tokens of the evaluator"), ("--app-tokens", "tokens of the app's agents"), ("--wall-minutes", "minutes")):
        p.add_argument(name, type=int, help=f"another limit: {what}")
    p.add_argument("--setup", help="another local setup file than deep_test_work/live.toml")
    only = p.add_mutually_exclusive_group()
    only.add_argument("--offline", action="store_true", help="the local rules and scripted faults; nothing is called")
    only.add_argument("--resume", metavar="RUN_ID", help="continue a run that was interrupted")
    only.add_argument("--rejudge", metavar="RUN_ID", help="judge the recorded answers of a run again; calls the evaluator only")
    only.add_argument("--replay", metavar="RUN_ID", help="work a recorded run out again from its files; nothing is called")
    only.add_argument("--compare", nargs=2, metavar=("A", "B"), help="report numbers or run IDs; reads the reports only")
    return p.parse_args(argv)


def replay(run_id, work, reports, say):
    now, old = runner.replay(run_id, work), reporting.of_run(run_id, reports)
    for line in reporting.first(now):
        say(line)
    if old is None:
        say("There is no report of this run to compare with.")
        return scoring.EXIT[now["decision"]["verdict"]]
    same = [c["rows"] for c in old["cases"]] == [c["rows"] for c in now["cases"]] and old["decision"]["suites"] == {k: list(v) for k, v in now["decision"]["suites"].items()}
    say("The same rows and points as in its report." if same else "This differs from its report.")
    return scoring.EXIT[now["decision"]["verdict"]] if same else 2


def main(argv=None, reports=runner.REPORTS, work=runner.WORK, say=print, **kw):
    """`kw`: replacements for the provider clients in tests."""
    argv = sys.argv[1:] if argv is None else argv
    a = arguments(argv)
    try:
        if a.compare:
            say(reporting.compare(*a.compare, reports))
            return 0
        if a.offline:
            return contracts.main(say)
        if a.replay:
            return replay(a.replay, work, reports, say)
        limits = {k: getattr(a, k) for k in runner.BUDGETS}
        old = runner.Ledger(work, a.resume or a.rejudge).plan() if a.resume or a.rejudge else None
        if a.resume and (a.full_review or a.inspect or a.case):
            raise runner.ConfigError("a run keeps the cases and the evaluation it was started with; use --rejudge for another one")
        profile = old["profile"] if old else "case" if a.case else a.profile
        cfg = raised(old["config"], limits) if a.resume else runner.load_config("case" if a.rejudge and a.case else profile, limits, a.setup or os.path.join(work, "live.toml"), a.full_review, a.inspect)
        c = runner.corpus_of(profile, work, old and old["sealed"])
        planned = [x for x in old["planned"] if a.resume or not a.case or x["case"] in a.case] if old else runner.instances(profile, c, a.case)
        if unknown := set(a.inspect) - {x["case"] for x in planned}:
            raise runner.ConfigError("not among the cases of this run: " + ", ".join(sorted(unknown)))
        if old and not planned:
            raise runner.ConfigError("that run has none of these cases")
        for line in runner.describe(c, cfg, planned, bool(a.rejudge)):
            say(line)
        if not a.live:
            say("Nothing was sent. Add --live to run this.")
            return 0
        say("The local rules come first.")
        if contracts.main(lambda line: None):
            say("Not run: a local rule doesn't hold. See --offline.")
            return 2
        kw = {"work": work, "say": say, "command": "python -m evaluations.pattern_detective " + " ".join(argv), **kw}
        run = runner.resume(a.resume, limits=limits, **kw) if a.resume else runner.rejudge(cfg, a.rejudge, only=a.case, **kw) if a.rejudge else runner.Run(c, cfg, planned, **kw)
        say(f"Run {run.id}")
        result = run.execute()
        for line in reporting.first(result):
            say(line)
        if not run.finished(result["cases"]):                   # nothing is published yet: the run can still be continued
            say(f"Not finished. Continue with --live --resume {run.id}")
            return scoring.EXIT[result["decision"]["verdict"]] or 2
        number, path = reporting.publish(result, reports, work)
        run.ledger.update(state="finished", report=number)
        shutil.rmtree(os.path.join(run.ledger.folder, "data"), ignore_errors=True)        # the working folders of the calls
        say(f"Report: {path}")
        return scoring.EXIT[result["decision"]["verdict"]]
    except (corpus.CorpusError, ReportError, TimeoutError, ValueError) as e:            # ConfigError is a ValueError
        say(f"Not run: {e}")
        return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")                    # a console may lack a character such as an arrow
    sys.exit(main())
