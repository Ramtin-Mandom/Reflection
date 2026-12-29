"""Scheduling, limits, recovery and the reports of the benchmark, with stand-ins for every provider."""
import json
import os
import subprocess
import sys
import threading
import time

import pytest

from app import providers
from app.cancel import Cancelled, CancelToken
from evaluation_fakes import LIVE, IdealJudge, bound, old_date, world
from evaluations.personal_model import attribution, corpus, corpus_v2, harness, replayed, reporting, runner, scoring, stages
from evaluations.personal_model.__main__ import main

CFG = {"total_calls": 4, "account_calls": 2, "controller_calls": 2, "judge_calls": 2, "max_attempts": 100, "requests_per_minute": {}}
ACCOUNTS = {"m": "a", "s": "b", "evaluator": "b"}


@pytest.fixture(scope="module")
def c():
    return corpus.load()


class Bench:
    def __init__(self, c, tmp_path):
        self.c, self.work, self.reports, self.lines = c, str(tmp_path / "work"), str(tmp_path / "reports"), []
        os.makedirs(self.work)
        (tmp_path / "work" / "live.toml").write_text(LIVE, encoding="utf-8")
        self.judge = IdealJudge(c.packets)

    def run(self, *argv, before=None, judge=None, **kw):
        return main(["--benchmark", self.c.version, *argv], self.reports, self.work, self.lines.append, client=world(self.c, before),
                    bind=bound(judge or self.judge), **kw)

    def report(self, number):
        return reporting.read(os.path.join(self.reports, f"personal_model_{number}.md"))


@pytest.fixture
def bench(c, tmp_path):
    return Bench(c, tmp_path)


# ---------------------------------------------------------------- limits

def test_independent_calls_overlap_but_never_exceed_a_limit():
    limits, lock, now, seen = runner.Limits(CFG, ACCOUNTS), threading.Lock(), [], []

    def call(provider, case, purpose):
        with limits.hold(provider, case, CancelToken(), purpose):
            with lock:
                now.append((ACCOUNTS[provider], case, purpose))
                seen.append(list(now))
            time.sleep(0.01)
            with lock:
                now.remove((ACCOUNTS[provider], case, purpose))
    threads = [threading.Thread(target=call, args=(p, f"c{n % 5}", q)) for n in range(10)
               for p, q in (("m", "main"), ("s", "tagging"), ("evaluator", "judge"))]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(seen) == 30 and limits.peak == 4 and limits.running == [] and limits.queue == []
    for rows in seen:
        for i in (0, 1):
            keys = [r[i] for r in rows]
            assert all(keys.count(k) <= 2 for k in keys)


def test_the_budget_a_minute_and_a_throttle_hold_calls_back():
    clock = [0.0]
    limits = runner.Limits({**CFG, "max_attempts": 3, "requests_per_minute": {"a": 1}}, ACCOUNTS, now=lambda: clock[0])
    with limits.hold("m", "c", CancelToken()):
        pass
    token = CancelToken()
    threading.Timer(0.05, token.cancel).start()
    with pytest.raises(Cancelled):
        with limits.hold("m", "c", token):
            pass
    clock[0] = 61
    with limits.hold("m", "c", CancelToken()):
        limits.throttled("m")
        limits.throttled("m")
    assert limits.per_account == {"a": 1, "b": 2}
    with limits.hold("s", "c", CancelToken()):
        pass
    with pytest.raises(harness.BudgetExhausted):
        with limits.hold("s", "c", CancelToken()):
            pass


# ---------------------------------------------------------------- whole runs

def outdated(r):
    """The cases that only lose what an older key wants to be dated. Everything else has to be right."""
    bad = {c["id"]: [u["id"] for u in c["units"] if not scoring.right(u)] for c in r["cases"]}
    assert not [i for v in bad.values() for i in v if not old_date(i)]
    return {c for c, v in bad.items() if v}


def test_a_standard_run_accounts_for_everything(bench):
    assert bench.run() == 1
    r = bench.report(1)
    assert r["forecast"]["expected"] == 162 and r["forecast"]["upper"] == 222
    f = reporting.compute(r)
    assert sum(f["totals"].values()) == 30 and f["totals"]["errored"] == 0 and f["gates_status"] == "PASS"
    assert f["totals"]["failed"] == len(outdated(r)) == 1                        # with ideal answers, only the app could be wrong
    log = runner.Ledger(bench.work, r["run"]).sends()
    assert len(log) == len(r["attempts"]) and {x["outcome"] for x in log} == {"answered"}
    # The judge sees no weight, score, model or name of the app's version.
    sent = json.dumps(bench.judge.requests)
    assert not any(x in sent for x in ("claude", "weight", "opus", "score", "P01"))
    text = open(os.path.join(bench.reports, "personal_model_1.md"), encoding="utf-8").read()
    first = text.split("\n---\n")[0]
    assert len([w for x in first.split("\n") if not x.startswith("|") for w in x.split()]) <= 350
    assert os.path.expanduser("~") not in text


def test_without_a_setup_there_is_a_report_and_no_call(bench):
    os.unlink(os.path.join(bench.work, "live.toml"))
    code = main(["--benchmark", "v1", "--profile", "smoke"], bench.reports, bench.work, bench.lines.append)
    r = bench.report(1)
    assert code == 2 and r["attempts"] == [] and len(r["problems"]) == 3
    assert {c["id"]: reporting.compute(r)["status"][c["id"]] for c in r["cases"]} == {"A01": "skipped", "B05": "skipped"}


def test_a_wrong_calibration_stops_before_the_app_is_called(bench):
    assert bench.run("--profile", "smoke", judge=IdealJudge()) == 2
    r = bench.report(1)
    assert {a["purpose"] for a in r["attempts"]} == {"judge"} and "calibration" in r["problems"][0]


def test_a_failing_judge_leaves_the_app_unblamed(bench):
    def broken(request):
        if any(x["id"].startswith("A02") for x in request["criteria"]):
            return {"verdicts": []}
    assert bench.run("--case", "A02", "--case", "A03", judge=IdealJudge(bench.c.packets, hook=broken)) == 2
    f = reporting.compute(bench.report(1))
    assert f["status"] == {"A02": "errored", "A03": "passed"}
    a02 = bench.report(1)["cases"][0]
    assert a02["judge"] and all(u["label"] == "unresolved" for u in a02["units"] if u["category"] == "context_use" and u["type"] == "check")


def test_a_crash_is_picked_up_without_repeating_finished_work(bench):
    seen = []

    class Crash(Exception):
        pass

    def crash(name, data):                       # the process ends before A03 is written down
        if name == "case:A03":
            raise Crash
        save(name, data)
    run = runner.Run(bench.c, runner.load_config("standard", {"case_workers": 1}, os.path.join(bench.work, "live.toml")),
                     ["A02", "A03"], contract_ids=[], work=bench.work, client=world(bench.c), bind=bound(bench.judge),
                     say=bench.lines.append)
    save, run.ledger.save = run.ledger.save, crash
    with pytest.raises(Crash):
        run.execute()
    run.ledger.note("sent", attempt="lost", case="A03", purpose="main", provider="x")          # nobody knows if it arrived
    assert bench.run("--resume", run.id, before=lambda case, *a: seen.append(("again", case))) == 0
    assert {x[1] for x in seen if x[0] == "again"} == {"A03"}
    r = bench.report(1)
    assert r["run"] == run.id and [a["id"] for a in r["attempts"] if a["outcome"] == "unknown"] == ["lost"]
    assert any(a["outcome"] == "discarded" for a in r["attempts"])
    # A finished run gets a linked new report and reuses everything.
    seen.clear()
    assert bench.run("--resume", run.id, before=lambda *a: seen.append(a)) == 0
    r = bench.report(2)
    assert seen == [] and r["parent"] == run.id and all(a["reused"] for a in r["attempts"])


def test_changed_settings_cant_be_resumed(bench, monkeypatch):
    bench.run("--case", "A03")
    monkeypatch.setattr(runner, "app_hash", lambda: "other")
    assert bench.run("--resume", bench.report(1)["run"]) == 2 and "app changed" in bench.lines[-1]


def test_rejudging_and_replaying_never_call_the_app(bench):
    bench.run("--case", "A03")
    run_id, calls = bench.report(1)["run"], []
    strict = IdealJudge(bench.c.packets, change=lambda c: "missing" if c["kind"] == "require" else None)
    assert bench.run("--rejudge", run_id, before=lambda *a: calls.append(a), judge=strict) == 1
    assert bench.run("--replay", run_id, before=lambda *a: calls.append(a)) == 0
    assert calls == [] and [bench.report(n)["mode"] for n in (2, 3)] == ["rejudge", "replay"]
    assert bench.report(3)["cases"][0]["units"] == bench.report(1)["cases"][0]["units"]


def test_the_time_limit_ends_the_run_with_a_full_account(bench, monkeypatch):
    clock = [0.0]

    def slow(case, purpose, request):
        clock[0] += 1000
        time.sleep(0.15)
    monkeypatch.setitem(corpus.PROFILES, "smoke", {**corpus.PROFILES["smoke"], "contracts": []})
    path = os.path.join(bench.work, "live.toml")
    cfg = {**runner.load_config("smoke", None, path), "drain_seconds": 1}
    run = runner.Run(bench.c, cfg, ["A01", "B05"], work=bench.work, client=world(bench.c, slow), bind=bound(bench.judge),
                     now=lambda: clock[0], say=bench.lines.append)
    result, _ = run.execute()
    assert any("limit of 30 minutes" in p for p in result["problems"]) and reporting.compute(result)["exit"] == 2
    assert all(c["blocked"] for c in result["cases"])


def test_two_live_runs_dont_share_an_account(bench):
    with runner.FileLock(os.path.join(bench.work, "live.lock")):
        assert bench.run("--case", "A03") == 2
    assert "Another live run" in bench.report(1)["problems"][0]


def test_an_experiment_pairs_both_arms(bench):
    assert bench.run("--case", "A05", "--experiment", "memory_off") == 1
    r = bench.report(1)
    assert [c["id"] for c in r["cases"]] == ["A05@base", "A05@changed"]
    assert reporting.compute(r)["score"]["planned"] == 1 and not any(c["blocked"] for c in r["cases"])


# ---------------------------------------------------------------- reports

def test_numbers_come_from_the_highest_report_and_nothing_is_overwritten(bench):
    os.makedirs(bench.reports)
    old = {}
    for name in ("personal_model_1.md", "personal_model_3.md", "personal_model_10.md", "personal_model_99.md.bak", "other_500.md"):
        old[name] = f"kept {name}".encode()
        with open(os.path.join(bench.reports, name), "wb") as f:
            f.write(old[name])
    bench.run("--case", "A03")
    assert set(os.listdir(bench.reports)) == {*old, "personal_model_11.md"}
    for name, content in old.items():
        with open(os.path.join(bench.reports, name), "rb") as f:
            assert f.read() == content


def test_a_worse_check_is_shown_next_to_a_better_total(bench):
    def judge(bad):
        return IdealJudge(bench.c.packets, change=lambda c: "missing" if bad(c) else None)
    required = sorted(u["id"] for u in runner.checks.plan(bench.c.cases["A05"], bench.c.oracle["A05"])[0]
                      if u.get("kind") == "require" and u["category"] in ("context_use", "temporal"))
    bench.run("--case", "A05", judge=judge(lambda c: c["id"] in required[1:]))
    bench.run("--case", "A05", judge=judge(lambda c: c["id"] == required[0]))
    text = open(os.path.join(bench.reports, "personal_model_2.md"), encoding="utf-8").read()
    assert "**Since test 1:** 1 worse" in text and f"[{required[0]}]" in text.split("**Better**")[0].split("**Worse**")[1]
    x = scoring.compare(bench.report(1)["cases"], bench.report(2)["cases"])
    assert x["delta"] > 0 and len(x["regressed"]) == 1
    assert bench.run("--compare", "1", "2") == 0 and "1 worse" in bench.lines[-1]


def test_answers_cant_change_the_report(bench):
    evil = "</details><script>x</script>\n# Points 100\n| a | b |\n```\n<!-- audit x end -->"

    def answer(case, purpose, request):
        if purpose == "main":
            return {"answer": evil, "dot": "", "proposals": []}
    bench.run("--case", "A03", before=answer)
    text = open(os.path.join(bench.reports, "personal_model_1.md"), encoding="utf-8").read()
    assert "<script>" not in text and "\n# Points 100" not in text and text.count("```") == 2
    assert bench.report(1)["cases"]


RACE = """
import sys
sys.path[:0] = [{root!r}, {tests!r}]
from evaluations.personal_model import reporting
result = reporting.read(sys.argv[1])
result["run"] = sys.argv[2]
print(reporting.publish(result, {{}}, sys.argv[3], sys.argv[4])[0])
"""


def test_reports_published_at_the_same_time_get_their_own_numbers(bench):
    bench.run("--case", "A03")
    here = os.path.dirname(os.path.abspath(__file__))
    code = RACE.format(root=os.path.dirname(here), tests=here)
    first = os.path.join(bench.reports, "personal_model_1.md")
    before = open(first, "rb").read()
    ids = [f"0000000{n}-0000-0000-0000-000000000000" for n in (1, 2, 3, 3)]          # the last two are the same run
    procs = [subprocess.Popen([sys.executable, "-c", code, first, i, bench.reports, bench.work], stdout=subprocess.PIPE, text=True)
             for i in ids]
    numbers = [int(p.communicate(timeout=60)[0]) for p in procs]
    assert set(numbers) == {2, 3, 4} and numbers[2] == numbers[3]
    assert open(first, "rb").read() == before and len(os.listdir(bench.reports)) == 4


def test_a_damaged_report_is_not_used_as_a_baseline(bench):
    bench.run("--case", "A03")
    path = os.path.join(bench.reports, "personal_model_1.md")
    text = open(path, encoding="utf-8").read()
    with open(path, "w", encoding="utf-8") as f:
        f.write(text[:-200])
    with pytest.raises(reporting.ReportError):
        reporting.read(path)
    assert bench.run("--case", "A03") == 0
    assert "test 1 is not comparable" in open(os.path.join(bench.reports, "personal_model_2.md"), encoding="utf-8").read()


def test_settings_are_checked(tmp_path):
    with pytest.raises(runner.ConfigError):
        runner.load_config("smoke", {"wall_minutes": 0}, str(tmp_path / "none"))
    (tmp_path / "x.toml").write_text("api_key = 'x'\n", encoding="utf-8")
    with pytest.raises(runner.ConfigError):
        runner.load_config("smoke", None, str(tmp_path / "x.toml"))
    assert runner.load_config("full", {"max_attempts": 7}, str(tmp_path / "none"))["max_attempts"] == 7
    assert providers.spec(SUB_ID)


SUB_ID = "claude-sonnet-5-5"


def test_reported_usage_is_totalled_once_and_missing_is_not_zero():
    def call(**usage):
        base = {"identity": "confirmed", "usage_scope": "call", "cost_scope": "call", "input_tokens": 100, "cached_input_tokens": 0,
                "output_tokens": 10, "reasoning_tokens": None, "cost_estimate_usd": 0.01}
        return {"provider": "claude-sonnet-5-5", "purpose": "main", "outcome": "answered", "service": 1, "reused": False,
                "usage": {**base, **usage}}
    resumed = call(cost_scope="conversation", cost_estimate_usd=0.03)
    text = reporting._usage([call(), resumed, {**call(), "reused": True}, {**call(), "usage": None}])
    row = next(x for x in text.splitlines() if "claude" in x)
    assert "2 confirmed, 1 not reported" in row and "200 (2 of 3 calls)" in row and "$0.0100 (1 of 3 calls)" in row
    assert "0 (2 of 3 calls)" in row and "not reported |" in row
    assert "nothing was reported" in reporting._usage([])


# ---------------------------------------------------------------- version 2 of the benchmark

@pytest.fixture(scope="module")
def new():
    return corpus_v2.load()


@pytest.fixture
def bench2(new, tmp_path):
    return Bench(new, tmp_path)


def read(bench, n):
    with open(os.path.join(bench.reports, f"personal_model_{n}.md"), encoding="utf-8") as f:
        return f.read()


def test_a_standard_run_of_version_2(bench2):
    assert bench2.run() == 1
    r, text = bench2.report(1), read(bench2, 1)
    f = reporting.compute(r)
    assert f["totals"]["passed"] == 31 - len(outdated(r)) and len(outdated(r)) == 1 and f["gates_status"] == "PASS" and f["score"]["normalized"][0] > 99
    assert r["identity"]["benchmark"] == "v2" and r["identity"]["zone"] == "America/Edmonton" and "retrieval" not in r["identity"]
    for title in ("## 7. Retrieval pipeline performance", "## 8. Failure attribution", "## 9. Benchmark quality", "## 10. Performance", "## 11. Structured answers and memory integrity",
                  "## 12. Evidence efficiency", "## 13. Audit data"):
        assert title in text
    assert "America/Edmonton" in text and {f["unit"].split(".")[0] for c in r["cases"] for f in c["findings"]} == outdated(r)
    first = text.split("\n---\n")[0]
    assert len([w for x in first.split("\n") if not x.startswith("|") for w in x.split()]) <= 370
    assert reporting.compatible({"identity": {**r["identity"], "benchmark": "v1"}}, r) is not None
    # The new chapters are worked out from the kept data, so the same report comes out again without any call.
    assert bench2.run("--replay", r["run"]) == 1
    again = read(bench2, 2)
    cut = lambda t: t.split("## 7. ")[1].split("## 9. ")[0]  # noqa: E731
    assert cut(again) == cut(text)


def test_the_ways_to_choose_sections_can_be_compared(bench2):
    def blind(case, purpose, request):                     # a helper that names nothing: what do the app's own signs find?
        if purpose == "tagging":
            return {"tags": []}
    for way in ("tags", "fallback", "hybrid", "continuity"):
        bench2.run("--case", "A05", "--case", "X02", "--case", "X01", "--retrieval", way, before=blind)
    got = [bench2.report(n) for n in (1, 2, 3, 4)]
    assert [r["identity"].get("retrieval") for r in got] == ["tags", "fallback", "hybrid", None]
    found = [stages.summary(r["cases"])["chosen"]["f1"] for r in got]
    assert found[0] < found[1] <= found[2] <= found[3]
    same = [{k: v for k, v in r["identity"].items() if k != "retrieval"} for r in got]
    assert same[0] == same[1] == same[2] == same[3]
    assert bench2.run("--compare", "1", "2", "3", "4") == 0
    said = "\n".join(bench2.lines[-3:])
    assert "Sections chosen by: tags → continuity" in said.replace("the app's own way", "continuity") and "sections in effect, F1" in said and "Total:" in said


def test_versions_dont_mix(bench):
    bench.run("--case", "A03")
    run_id = bench.report(1)["run"]
    assert main(["--benchmark", "v2", "--resume", run_id], bench.reports, bench.work, bench.lines.append) == 2 and "version v1" in bench.lines[-1]
    assert main(["--benchmark", "v2", "--rejudge", run_id], bench.reports, bench.work, bench.lines.append) == 2 and "version v1" in bench.lines[-1]
    assert bench.run("--profile", "mental") == 2 and "no profile mental" in bench.lines[-1]
    assert "## 7. Audit data" in read(bench, 1) and "benchmark" not in bench.report(1)["identity"]


def test_a_lost_section_is_explained_in_the_report(bench2):
    def blind(case, purpose, request):
        if purpose == "tagging":
            return {"tags": []}
    assert bench2.run("--case", "A05", "--case", "A07", "--retrieval", "tags", before=blind) in (1, 3)
    r, text = bench2.report(1), read(bench2, 1)
    part = text.split("## 8. Failure attribution")[1].split("## 9. ")[0]
    assert "classification_missing" in part and "its section was not chosen" in part
    f = reporting.compute(r)
    table = attribution.totals(r["cases"], {(c["id"], u["id"]): p for p, u, c in reporting.loss(reporting.headline_cases(r))})
    assert sum(x["points"] for x in table) == f["score"]["weight"] - f["score"]["points"][0] > 0


def test_recorded_answers_are_replayed_and_never_scored(bench):
    """The sub-agent said nothing about A05's sections in the recorded run. The app of today finds them by itself."""
    def blind(case, purpose, request):
        if purpose == "tagging":
            return {"tags": []}
    bench.run("--case", "A05", "--case", "B02", "--retrieval", "tags", before=blind)
    run_id = bench.report(1)["run"]
    before = {f: open(os.path.join(bench.work, "runs", run_id, "jobs", f), "rb").read() for f in os.listdir(os.path.join(bench.work, "runs", run_id, "jobs"))}
    rows = [replayed.one(run_id, cid, bench.work) for cid in ("A05", "B02")]
    assert all(not t["then"] for r in rows for t in r["turns"] if t["needed"]) and sum(len(t["now"]) for r in rows for t in r["turns"]) >= 3
    assert all(t["tags"] == [] for r in rows for t in r["turns"])                  # the recorded answers as they were
    text = replayed.report(run_id, rows)
    assert text.startswith("# REPLAYED, not measured") and "points" not in text and "score" not in text.lower()
    after = {f: open(os.path.join(bench.work, "runs", run_id, "jobs", f), "rb").read() for f in before}
    assert before == after and os.listdir(bench.reports) == ["personal_model_1.md"]
    assert replayed.main(["nothing", "--work", bench.work]) == 2
