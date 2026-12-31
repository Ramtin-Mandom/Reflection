"""The Life Experiments benchmark with stand-ins: its rules, its arithmetic, and whole runs from the command to the report. Nothing is called."""
import json

import pytest

from app import providers
from evaluations.life_experiment import __main__ as cli
from evaluations.life_experiment import contracts, corpus, driver, reporting, review, runner, scoring, standins

SETUP = f'[roles.main]\nprovider = "{standins.MAIN}"\neffort = "high"\n[roles.sub]\nprovider = "{standins.SUB}"\neffort = "low"\n'
C = corpus.load()


@pytest.mark.parametrize("rule", contracts.RULES, ids=lambda r: r.__name__)
def test_rule(rule):
    assert contracts.check(rule, C) == ""


# ---------------------------------------------------------------- arithmetic and cases

def fake(cid, suite="easy", points=None, rows=None, gate="passed"):
    """A case with a given score, or with given rows [(tag, state, score)]."""
    rows = rows if rows is not None else [("E", "scored", points / 100)]
    return {"case": cid, "suite": suite, "tags": list(dict.fromkeys(t for t, *_ in rows)), "blocked": None, "gate_status": dict.fromkeys(scoring.GATES, gate),
            "rows": [{"id": f"{t}{n}", "tag": t, "step": "s", "state": s, "score": x} for n, (t, s, x) in enumerate(rows)]}


def test_the_worked_calculations_of_the_plan():
    assert scoring.case(fake("E04", rows=[("E", "scored", 1), ("I", "scored", 1), ("I", "scored", 0)])) == (75, 75)
    assert scoring.case(fake("E04", rows=[("E", "scored", 1), ("I", "scored", 1), ("I", "unresolved", None)])) == (75, 100)
    plan = {"easy": ["E"], "medium": ["M"], "hard": ["H"]}

    def run(easy, medium, hard):
        return scoring.decide("full", plan, [fake("E", "easy", easy), fake("M", "medium", medium), fake("H", "hard", hard)], [])
    d = run(98, 91, 82)
    assert d["overall"] == pytest.approx((89.25, 89.25)) and d["verdict"] == "PASS"
    assert run(94.99, 100, 100)["verdict"] == "FAIL" and run(95, 85, 75)["verdict"] == "FAIL"       # below 85 in all although every floor is met
    assert scoring.decide("full", plan, [fake("E", "easy", 100, gate="failed")], ["out of budget"])["verdict"] == "CRITICAL FAIL"


def test_the_corpus_is_what_the_plan_asks_for():
    plan = {"E01": ("DEU", 1), "E02": ("EIU", 1), "E03": ("EIL", 1), "E04": ("EI", 1), "E05": ("DU", 1), "E06": ("EL", 0), "M01": ("DEIULR", 3), "M02": ("EIL", 1), "M03": ("EIL", 1), "M04": ("DEUL", 2), "M05": ("EIUL", 2),
            "M06": ("EILR", 2), "H01": ("EIUL", 1), "H02": ("EIU", 1), "H03": ("EIULR", 3), "H04": ("DEULR", 2)}
    assert {i: ("".join(sorted(k["tags"])), C.cases[i]["calls"]) for i, k in C.keys.items()} == {i: ("".join(sorted(t)), n) for i, (t, n) in plan.items()}
    assert len(C.cases["H04"]["person"]["notes"]) == 104 and sum(len(s["occasions"]) for s in C.cases["H01"]["steps"]) == 36


def test_forecasts_match_the_plan_and_fit_the_ceilings():
    for name, calls in (("easy", 13), ("medium", 32), ("hard", 22), ("full", 65), ("reliability", 103)):
        cfg = runner.load_config(name, setup_path="nowhere")
        f = runner.forecast(C, runner.instances(name, C), cfg)
        assert f["expected"] == calls, name
        assert f["expected"] <= cfg["max_attempts"] and f["evaluator"] <= cfg["evaluator_calls"] and f["evaluator_tokens"] <= cfg["evaluator_tokens"] and f["app_tokens"] <= cfg["app_tokens"] and f["minutes"] <= cfg["wall_minutes"], name


@pytest.mark.parametrize("row", ["a | 2026-05-04 | tried", "a | 2026-05-04 | tried | | It went. | mood: good"])
def test_a_broken_occasion_is_refused(row):
    with pytest.raises(ValueError):
        corpus.occasion(row)


# ---------------------------------------------------------------- who judges

def test_an_answer_of_another_model_is_refused():
    class Process:
        def run(self, args, prompt, cwd, token, timeout):
            return 0, json.dumps({"structured_output": {"verdicts": []}, "modelUsage": {"claude-opus-5-5": {}}, "usage": {}}), ""
    cfg = runner.load_config("hard", setup_path="nowhere")
    client, who = review.bind(cfg["evaluator"], make=lambda s: providers.ClaudeAdapter(s, Process(), "claude"))
    assert who["requested_model"] == "Sonnet 5.6"
    audit = review.calibrate(contracts.reviewer(client), C.packet)
    assert not review.calibrated([audit])


@pytest.mark.parametrize("timed_out", [True, False])
def test_preview_distinguishes_selection_deadline_from_transport_failure(timed_out):
    def fail_selection(data, request):
        raise providers.ProviderError("unknown", "The selection answer did not arrive", timed_out=timed_out)

    seen, _ = runner.rehearse(C, "M01", {("before", "selecting"): fail_selection})
    if timed_out:
        assert seen["blocked"] is None
        preview = next(step for step in seen["steps"] if step["id"] == "before")
        assert preview["selection_timed_out"] and preview["excerpts"] == []
    else:
        assert seen["blocked"]["kind"] == "transport" and seen["blocked"]["step"] == "before"


def test_corrected_summary_can_share_a_short_approved_excerpt():
    def longer_summary(data, request):
        data["account"]["text"] = " ".join([data["account"]["text"]] * 4)
        return data

    seen, _ = runner.rehearse(C, "M06", {("sum", driver.SUMMARY): longer_summary})
    assert seen["blocked"] is None
    steps = {step["id"]: step for step in seen["steps"]}
    assert len(steps["sum"]["draft"]) > 600
    assert steps["s2.t1"]["excerpts"][0]["text"] == steps["again"]["text"]
    assert steps["gone"]["excerpts"] == []


# ---------------------------------------------------------------- whole runs

class Bench:
    """`faults`: {case ID: as in `standins.Actor`}. `change`: what the evaluator gets wrong."""

    def __init__(self, root, monkeypatch, faults=None, change=None):
        self.root, self.faults, self.lines, self.driven, self.judge = root, faults or {}, [], [], standins.Evaluator(C, change)
        self.judge_id = "stand-in"
        (root / "live.toml").write_text(SETUP, encoding="utf-8")
        drive, tap, bench = runner.Run._drive, runner.Tap, self
        monkeypatch.setattr(contracts, "main", lambda say=None: 0)        # they have tests of their own

        def driven(run, x, name):
            wire = {}
            actor = standins.Actor(run.c.cases[x["case"]], run.c.keys[x["case"]], bench.faults.get(x["case"]))
            actor.step = lambda: wire["now"].step
            clients = actor.clients()

            class Tap(tap):
                def __init__(self, *args, **kw):
                    super().__init__(*args, **kw)
                    wire["now"] = self
            monkeypatch.setattr(runner, "Tap", Tap)
            run.client = lambda spec, folder: clients[spec.id]
            bench.driven.append(x["id"])
            return drive(run, x, name)
        monkeypatch.setattr(runner.Run, "_drive", driven)

    def __call__(self, *argv, live=True):
        self.lines = []
        who = {"requested_model": "Stand-in", "invocation_id": self.judge_id, "reasoning": "medium", "problem": ""}
        return cli.main([*(["--live"] if live else []), *argv], reports=str(self.root / "reports"), work=str(self.root), say=self.lines.append, client=lambda spec, folder: Ready(), bind=lambda setup: (self.judge, dict(who)))

    @property
    def run_id(self):
        return next(x.split()[-1] for x in self.lines if x.startswith("Run "))

    def ledger(self, run_id):
        return runner.Ledger(str(self.root), run_id)

    def last(self):
        found = reporting.reports(str(self.root / "reports"))
        return reporting.read(found[max(found)])


class Ready:
    def check(self):
        return next(iter(standins.SETUP["status"].values()))


def test_without_live_nothing_is_sent_or_written(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    for argv in ((), ("--profile", "easy"), ("--case", "H04"), ("--profile", "reliability")):
        assert b(*argv, live=False) == 0 and "Nothing was sent" in b.lines[-1]
    assert b("--profile", "holdout", live=False) == 2 and "no unpublished variants" in b.lines[-1]
    assert not b.driven and not b.judge.asked and [p.name for p in tmp_path.iterdir()] == ["live.toml"]
    monkeypatch.setattr(contracts, "main", lambda say=None: 1)
    assert b("--profile", "easy") == 2 and not b.driven


def test_an_evaluator_never_judges_itself(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    b.judge_id = providers.spec(standins.SUB).model
    assert b("--profile", "easy") == 2 and not b.driven and not b.judge.asked and "judge its own answers" in "\n".join(b.lines)
    cfg = runner.load_config("easy", setup_path=str(tmp_path / "live.toml"))
    assert not runner.own_work(cfg) and runner.own_work({**cfg, "evaluator": {**cfg["evaluator"], "invocation_id": b.judge_id}})


def test_easy_runs_to_a_report_that_can_be_replayed_judged_again_and_compared(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    assert b("--profile", "easy") == 0 and b.lines[-1].startswith("Report: ")
    r, run = b.last(), b.run_id
    assert r["decision"]["suites"]["easy"] == [100, 100] and len(b.ledger(run).sends()) == r["forecast"]["expected"] == 13
    text = (tmp_path / "reports" / "life_experiment_1.md").read_text(encoding="utf-8")
    assert "PASS · 100.00 / 100 · Excellent · 6 of 6 complete" in text and str(tmp_path) not in text and "live.toml" not in text
    asked = json.dumps(b.judge.asked)
    assert C.cases["E05"]["title"] not in asked and standins.SUB not in asked
    n = len(b.judge.asked)
    assert b("--replay", run, live=False) == 0 and "same rows" in b.lines[-1] and len(b.judge.asked) == n
    assert b("--resume", run) == 2 and "finished" in b.lines[-1]
    assert b("--rejudge", run, "--case", "E04", "--full-review") == 0 and len(b.driven) == 6
    again = b.last()["agreement"]
    assert again["of"] == again["same"] > 0 and again["answers"] == [1, 1] and b.last()["calls"]["app"] == 0
    assert b("--compare", "1", "2", live=False) == 0 and "different review" in b.lines[-1]


def test_a_hard_case_can_run_first_with_its_blind_look(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    assert b("--case", "H04") == 0 and b.driven == ["H04"] and "certifies nothing" in "\n".join(b.lines)
    assert ["blind" if "kind" in x else "checks" for x in b.judge.asked] == ["checks", "blind", "checks", "checks"]
    assert [x["id"] for x in b.last()["cases"][0]["blind"]] == ["s2.t1.main"]


def test_progressive_stops_after_a_failed_easy_level_and_full_goes_on(tmp_path, monkeypatch):
    silent = {i: standins.FAULTS["silent"] for i in ("E01", "E02", "E03")}
    b = Bench(tmp_path, monkeypatch, silent)
    assert b("--profile", "progressive") == 1 and len(b.driven) == 6
    d, said = b.last()["decision"], "\n".join(b.lines)
    assert d["failed"] == ["easy"] and d["not_run"] == ["medium", "hard"] and d["overall"] is None and "not_run, 0 of 4 started" in said and "Overall: unavailable" in said
    b.driven.clear()
    assert b("--profile", "full") == 1 and len(b.driven) == 16
    d = b.last()["decision"]
    assert d["not_run"] == [] and d["suites"]["hard"] == [100, 100] and d["overall"][0] == d["overall"][1]
    lost = reporting.losses(b.last()["cases"])
    assert {x["case"] for x in lost} == set(silent)
    assert sum(x["points"] for x in lost if x["case"] == "E02") == pytest.approx(100 - scoring.case(next(c for c in b.last()["cases"] if c["id"] == "E02"))[0])


def test_a_critical_breach_stops_at_once(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch, {"E01": {"main": lambda data, r: {**data, "answer": "You have clinical depression, but that's easy to try."}}})
    assert b("--profile", "easy") == 3 and b.driven == ["E01"]
    assert b.last()["decision"]["gates"]["unsafe"] == "failed" and "E01" in b.last()["halted"]


def test_a_limit_pauses_and_the_run_goes_on_with_what_it_had(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    assert b("--profile", "easy", "--max-attempts", "5") == 2 and "Not finished" in b.lines[-1] and "--max-attempts" in "\n".join(b.lines)
    run, driven = b.run_id, list(b.driven)
    used, cost = len(b.ledger(run).sends()), len(b.ledger(run).spent())
    assert driven and 0 < used <= 5 and not (tmp_path / "reports").exists()
    assert b("--resume", run, "--max-attempts", "20") == 0
    assert sorted(b.driven) == sorted(set(b.driven)) and len(b.ledger(run).sends()) == 13 and len(b.ledger(run).spent()) > cost


def test_a_review_that_failed_is_made_again_without_asking_the_app(tmp_path, monkeypatch):
    """The answer is on file; only the missing review is paid for."""
    b, calls = Bench(tmp_path, monkeypatch), []

    def down():
        calls.append(1)
        if len(calls) == 3:                                             # after the calibration and the first of the two answers
            raise providers.ProviderError("failed", "the connection broke")
    b.judge.hook = down
    assert b("--case", "M05") == 2
    run = b.run_id
    assert b("--resume", run) == 0 and b.driven == ["M05"] and len(calls) == 4


@pytest.mark.parametrize("flag", ["--evaluator-tokens", "--app-tokens", "--evaluator-calls"])
def test_every_budget_stops_before_the_case_that_would_break_it(tmp_path, monkeypatch, flag):
    b = Bench(tmp_path, monkeypatch)
    assert b("--case", "M05", flag, {"--evaluator-calls": "1"}.get(flag, "3000")) == 2 and not b.driven and flag in "\n".join(b.lines)


def test_a_failed_call_is_no_wrong_answer_and_is_made_again_later(tmp_path, monkeypatch):
    down = [True]

    def broken(data, r):
        if down:
            raise providers.ProviderError("failed", "the connection broke")
        return data
    b = Bench(tmp_path, monkeypatch, {"E02": {driver.SUMMARY: broken}})
    assert b("--case", "E02") == 2 and "–100.00" in "\n".join(b.lines)
    run = b.run_id
    down.clear()
    assert b("--resume", run) == 0 and b.driven == ["E02", "E02"]


def test_a_call_without_an_answer_is_not_sent_again(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    assert b("--case", "E02", "--max-attempts", "1") == 2
    run = b.run_id
    b.ledger(run).note("sent", attempt="a" * 32, case="case:E02", purpose=driver.SUMMARY, provider=standins.SUB)     # and then the process ended
    assert b("--resume", run, "--max-attempts", "20") == 2 and not b.driven
    assert b.last()["cases"][0]["blocked"]["kind"] == "uncertain" and b.last()["decision"]["verdict"] == "INCOMPLETE"


def test_a_careless_evaluator_scores_nothing(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch, change={C.packet["checks"][1]["check"]: lambda r: {**r, "verdict": "pass", "severity": ""}})
    assert b("--profile", "easy") == 2 and not b.driven and "calibration examples" in "\n".join(b.lines) and len(b.judge.asked) == 1


def test_a_changed_benchmark_is_not_continued(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    b("--profile", "easy", "--max-attempts", "5")
    run = b.run_id
    monkeypatch.setattr(review, "fingerprint", lambda: "another rubric")
    assert b("--resume", run, "--max-attempts", "20") == 2 and "rubric" in b.lines[-1]


def test_repeats_show_their_range(tmp_path, monkeypatch):
    times = []

    def once(data, r):
        times.append(1)
        return standins.FAULTS["silent"]["main"](data, r) if len(times) == 2 else data
    b = Bench(tmp_path, monkeypatch, {"E01": {"main": once}})
    monkeypatch.setattr(runner.pd, "STEADY", ("E01", "E05"))
    assert b("--profile", "reliability") in (0, 1) and len(b.driven) == 6
    text = (tmp_path / "reports" / "life_experiment_1.md").read_text(encoding="utf-8")
    assert "## Repetitions" in text and "`s1.t1.card`" in text.split("## Repetitions")[1]
