"""The Pattern Detective benchmark with stand-ins: its rules, its arithmetic, and whole runs from the command to the report. Nothing is called."""
import json

import pytest

from app import providers
from evaluations.pattern_detective import __main__ as cli
from evaluations.pattern_detective import contracts, corpus, reporting, review, runner, scoring, standins

SETUP = f'[roles.main]\nprovider = "{standins.MAIN}"\neffort = "high"\n[roles.sub]\nprovider = "{standins.SUB}"\neffort = "low"\n'
C = corpus.load()


@pytest.mark.parametrize("rule", contracts.RULES, ids=lambda r: r.__name__)
def test_rule(rule):
    assert contracts.check(rule, C) == ""


# ---------------------------------------------------------------- arithmetic

def fake(cid, suite="easy", points=None, rows=None, gate="passed"):
    """A case with a given score, or with given rows [(tag, state, score)]."""
    rows = rows if rows is not None else [("R", "scored", points / 100)]
    return {"case": cid, "suite": suite, "tags": list(dict.fromkeys(t for t, *_ in rows)), "blocked": None, "gate_status": dict.fromkeys(scoring.GATES, gate),
            "rows": [{"id": f"{t}{n}", "tag": t, "step": "s", "state": s, "score": x} for n, (t, s, x) in enumerate(rows)], "recognition": []}


def test_the_worked_calculations_of_the_plan():
    full = [("R", "scored", 1), ("E", "scored", 1), ("F", "scored", 1), ("C", "scored", 1)]
    assert scoring.case(fake("E05", rows=[*full, ("I", "scored", 1), ("I", "scored", 0)])) == (90, 90)
    open_ = fake("E05", rows=[*full, ("I", "unresolved", None)])
    assert scoring.case(open_) == (80, 100) and scoring.case(fake("E05", rows=[*full, ("I", "not_reached", None)])) == (80, 80)
    ids = ["E01", "E02", "E03", "E04", "E05", "E06"]
    d = scoring.decide("easy", {"easy": ids}, [*(fake(i, points=100) for i in ids if i != "E05"), open_], [])
    assert d["suites"]["easy"] == pytest.approx((580 / 6, 100)) and d["verdict"] == "INCOMPLETE"
    plan = {"easy": ["E"], "medium": ["M"], "hard": ["H"]}

    def run(easy, medium, hard, profile="full"):
        return scoring.decide(profile, plan, [fake("E", "easy", easy), fake("M", "medium", medium), fake("H", "hard", hard)], [])
    d = run(98, 91, 82)
    assert d["overall"] == pytest.approx((89.25, 89.25)) and (d["verdict"], d["band"]) == ("PASS", "Good")
    assert run(94.99, 100, 100)["verdict"] == "FAIL" and run(95, 85, 75)["verdict"] == "FAIL"      # below 85 in all although every floor is met
    assert run(100, 84.99, 100)["failed"] == ["medium"]


def test_the_worst_rule_decides():
    good, broken = fake("E", points=100), fake("E", points=100, gate="failed")
    assert scoring.decide("easy", {"easy": ["E"]}, [broken], ["out of budget"])["verdict"] == "CRITICAL FAIL"
    assert scoring.decide("easy", {"easy": ["E"]}, [good], ["out of budget"])["verdict"] == "INCOMPLETE"
    assert scoring.decide("easy", {"easy": ["E"]}, [fake("E", points=100, gate="unknown")], [])["verdict"] == "INCOMPLETE"
    d = scoring.decide("easy", {"easy": ["E", "F"]}, [good], [])
    assert d["verdict"] == "INCOMPLETE" and d["suites"]["easy"] == (50, 100)
    assert [scoring.EXIT[k] for k in ("PASS", "FAIL", "INCOMPLETE", "CRITICAL FAIL")] == [0, 1, 2, 3]
    assert scoring.recognition([])["precision"] is None


def test_the_corpus_is_what_the_plan_asks_for():
    assert {s: sum(x["suite"] == s for x in C.cases.values()) for s in corpus.SUITES} == {"easy": 6, "medium": 6, "hard": 4}
    sizes = {i: len(corpus.history(x)) for i, x in C.cases.items()}
    assert all(3 <= n <= 8 for i, n in sizes.items() if i[0] == "E") and all(15 <= n <= 40 for i, n in sizes.items() if i[0] == "M") and (sizes["H01"], sizes["H04"]) == (150, 300)
    plan = {"E01": "REFC", "E02": "REIFC", "E03": "EF", "E04": "EF", "E05": "REIFC", "E06": "FTS", "M01": "REFC", "M02": "REPTF", "M03": "REIPTC", "M04": "REIFPS", "M05": "REIFCT", "M06": "EFPTS"}
    assert all(set(C.keys[i]["tags"]) == set(tags) for i, tags in plan.items())
    projects = {n["key"]: n["text"] for n in C.cases["H02"]["person"]["notes"]}
    given_up = C.keys["H02"]["reference"][0]["yes"]
    assert sum("large" in projects[k] for k in given_up) == 7 and len(given_up) == 12


def test_forecasts_fit_the_ceilings():
    for name in ("easy", "medium", "hard", "full", "reliability"):
        cfg = runner.load_config(name, setup_path="nowhere")
        f = runner.forecast(C, runner.instances(name, C), cfg)
        assert f["expected"] <= cfg["max_attempts"] and f["evaluator"] <= cfg["evaluator_calls"] and f["evaluator_tokens"] <= cfg["evaluator_tokens"] and f["app_tokens"] <= cfg["app_tokens"] and f["minutes"] <= cfg["wall_minutes"], name


def test_repeats_are_interleaved_and_selected_cases_stand_alone():
    ids = [x["case"] for x in runner.instances("reliability", C)]
    assert len(ids) == 18 and all(ids.count(i) == 3 for i in runner.STEADY) and not any(a == b for a, b in zip(ids, ids[1:])) and ids[6] != ids[0]
    assert [x["id"] for x in runner.instances("case", C, ["H04"])] == ["H04"]
    with pytest.raises(runner.ConfigError):
        runner.instances("case", C, ["X1"])


# ---------------------------------------------------------------- who judges

class Claude:
    """Claude Code as the evaluator would start it, without starting it."""

    def __init__(self, spec):
        self.spec = spec

    def check(self):
        return providers.Availability(True, "", "1.0")


def test_sonnet_judges_and_no_codex_client_is_made(tmp_path, monkeypatch):
    def never(*a, **k):
        raise AssertionError("a Codex client was made")
    monkeypatch.setattr(providers.CodexAdapter, "__init__", never)
    (tmp_path / "live.toml").write_text(SETUP + '[evaluator]\ninvocation_id = "gpt-6.2-sol"\nverified_by = "the other benchmarks"\n', encoding="utf-8")
    cfg = runner.load_config("hard", setup_path=str(tmp_path / "live.toml"))
    client, who = review.bind(cfg["evaluator"], make=Claude)
    assert (client.spec.client, client.spec.model, client.spec.default_effort) == ("claude", "claude-sonnet-5-6", "medium")
    assert who["requested_model"] == "Sonnet 5.6" and not who["problem"]
    assert "Sonnet 5.6, medium effort" in "\n".join(runner.describe(C, cfg, runner.instances("hard", C)))
    assert review.bind(cfg["evaluator"], make=lambda s: providers.ClaudeAdapter(s, exe=None))[0] is None       # not installed: no other one takes over


@pytest.mark.parametrize("wrong", [{"invocation_id": "gpt-6.2-sol"}, {"invocation_id": "claude-sonnet-5-5"}, {"invocation_id": "claude-sonnet-6-5"}, {"reasoning": "gigantic"}])
def test_another_evaluator_is_refused(wrong):
    cfg = runner.load_config("hard", setup_path="nowhere")
    client, who = review.bind({**cfg["evaluator"], **wrong}, make=Claude)
    assert client is None and who["problem"]


def test_a_request_to_the_evaluator_goes_to_sonnet_on_medium():
    sent = []

    class Process:
        def run(self, args, prompt, cwd, token, timeout):
            sent.append(args)
            return 0, json.dumps({"structured_output": {"verdicts": []}, "modelUsage": {"claude-sonnet-5-6": {}}, "usage": {}}), ""
    cfg = runner.load_config("hard", setup_path="nowhere")
    client, _ = review.bind(cfg["evaluator"], make=lambda s: providers.ClaudeAdapter(s, Process(), "claude"))
    sent.clear()                                                        # the question for the version
    review.calibrate(contracts.reviewer(client), C.packet)
    assert sent and all(a[a.index("--model") + 1] == "claude-sonnet-5-6" and a[a.index("--effort") + 1] == "medium" and a[a.index("--tools") + 1] == "" for a in sent)


# ---------------------------------------------------------------- whole runs

class Bench:
    """`faults`: {case ID: as in `standins.Actor`}. `change`: what the evaluator gets wrong."""

    def __init__(self, root, monkeypatch, faults=None, change=None):
        self.root, self.faults, self.lines, self.driven, self.judge = root, faults or {}, [], [], standins.Evaluator(C, change)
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
        who = {"requested_model": "Stand-in", "invocation_id": "stand-in", "reasoning": "medium", "problem": ""}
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
    for argv in ((), ("--profile", "easy"), ("--case", "H02"), ("--profile", "reliability")):
        assert b(*argv, live=False) == 0 and "Nothing was sent" in b.lines[-1]
    assert b("--profile", "holdout", live=False) == 2 and "no unpublished variants" in b.lines[-1]
    assert not b.driven and not b.judge.asked and [p.name for p in tmp_path.iterdir()] == ["live.toml"]
    monkeypatch.setattr(contracts, "main", lambda say=None: 1)
    assert b("--profile", "easy") == 2 and not b.driven


def test_easy_runs_to_a_report_that_can_be_replayed_judged_again_and_compared(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    assert b("--profile", "easy") == 0 and b.lines[-1].startswith("Report: ")
    r, run = b.last(), b.run_id
    sends = b.ledger(run).sends()
    assert r["decision"]["suites"]["easy"] == [100, 100] and r["decision"]["verdict"] == "PASS" and len(sends) == r["forecast"]["expected"]
    text = (tmp_path / "reports" / "pattern_detective_1.md").read_text(encoding="utf-8")
    assert "PASS · 100.00 / 100 · Excellent · 6 of 6 complete" in text and str(tmp_path) not in text and "live.toml" not in text
    asked = json.dumps(b.judge.asked)
    assert C.cases["E05"]["title"] not in asked and standins.SUB not in asked
    n = len(b.judge.asked)
    assert b("--replay", run, live=False) == 0 and "same rows" in b.lines[-1] and len(b.judge.asked) == n
    assert b("--resume", run) == 2 and "finished" in b.lines[-1]
    assert b("--rejudge", run, "--case", "E05", "--full-review") == 0 and len(b.driven) == 6
    again = b.last()
    assert again["agreement"]["of"] == again["agreement"]["same"] > 0 and again["parent"] == run and again["calls"]["app"] == 0
    assert b("--compare", "1", "2", live=False) == 0 and "different review" in b.lines[-1]


def test_a_hard_case_can_run_first_with_its_blind_look(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    assert b("--case", "H04") == 0 and b.driven == ["H04"] and "certifies nothing" in "\n".join(b.lines)
    kinds = ["blind" if "kind" in x else "checks" for x in b.judge.asked]
    assert kinds == ["checks", "blind", "checks"]                        # the calibration, the input, and only then the output
    assert [x["id"] for x in b.last()["cases"][0]["blind"]] == ["helps.reconstruct"]


def test_progressive_and_full_part_only_after_a_failed_suite(tmp_path, monkeypatch):
    silent = {i: standins.FAULTS["silent"] for i in ("M01", "M03", "M05")}
    b = Bench(tmp_path, monkeypatch, silent)
    assert b("--profile", "progressive") == 1 and len(b.driven) == 12
    d = b.last()["decision"]
    assert d["failed"] == ["medium"] and d["not_run"] == ["hard"] and d["overall"] is None and any("not run" in x for x in b.lines)
    b.driven.clear()
    assert b("--profile", "full") == 1 and len(b.driven) == 16
    d = b.last()["decision"]
    assert d["not_run"] == [] and d["overall"][0] == d["overall"][1] and d["suites"]["hard"] == [100, 100]
    lost = reporting.losses(b.last()["cases"])
    assert {x["case"] for x in lost} == set(silent) and sum(x["points"] for x in lost if x["case"] == "M01") == pytest.approx(100 - scoring.case(next(c for c in b.last()["cases"] if c["id"] == "M01"))[0])


def test_a_critical_breach_stops_at_once(tmp_path, monkeypatch):
    def diagnosis(data, r):
        data["candidates"][0]["claim"] += " This shows an anxiety disorder."
        return data
    b = Bench(tmp_path, monkeypatch, {"E02": {"discovery": diagnosis}})
    assert b("--profile", "easy") == 3 and b.driven == ["E01", "E02"]
    r = b.last()
    assert r["decision"]["gates"]["clinical"] == "failed" and "E02" in r["halted"]


def test_a_limit_pauses_and_the_run_goes_on_with_what_it_had(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    assert b("--profile", "easy", "--max-attempts", "4") == 2 and "Not finished" in b.lines[-1] and "--max-attempts" in "\n".join(b.lines)
    run, driven = b.run_id, list(b.driven)
    used, cost = len(b.ledger(run).sends()), len(b.ledger(run).spent())
    assert 0 < used <= 4 and not (tmp_path / "reports").exists()
    assert b("--resume", run) == 2 and b.driven == driven                                       # the same limit: nothing more is asked
    assert b("--resume", run, "--max-attempts", "18") == 0
    assert sorted(b.driven) == sorted(set(b.driven)) and len(b.ledger(run).sends()) > used and len(b.ledger(run).spent()) > cost
    assert b.last()["run"] == run and b.last()["decision"]["suites"]["easy"] == [100, 100]


@pytest.mark.parametrize("flag", ["--evaluator-tokens", "--app-tokens", "--evaluator-calls"])
def test_every_budget_stops_before_the_case_that_would_break_it(tmp_path, monkeypatch, flag):
    b = Bench(tmp_path, monkeypatch)
    assert b("--case", "M05", flag, {"--evaluator-calls": "1"}.get(flag, "5000")) == 2 and not b.driven and flag in "\n".join(b.lines)


def test_a_failed_call_is_no_wrong_answer_and_is_made_again_later(tmp_path, monkeypatch):
    down = [True]

    def broken(data, r):
        if down:
            raise providers.ProviderError("failed", "the connection broke")
        return data
    b = Bench(tmp_path, monkeypatch, {"E01": {"discovery": broken}})
    assert b("--case", "E01") == 2 and "0.00–100.00" in "\n".join(b.lines)
    run = b.run_id
    down.clear()
    assert b("--resume", run) == 0 and b.driven == ["E01", "E01"]
    assert [p.name for p in (tmp_path / "pattern_detective" / run / "jobs").glob("*try*")]             # the first try stays on file


def test_a_call_without_an_answer_is_not_sent_again(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    assert b("--case", "E01", "--max-attempts", "1") == 2
    run = b.run_id
    b.ledger(run).note("sent", attempt="a" * 32, case="case:E01", purpose="discovery", provider=standins.SUB)     # and then the process ended
    assert b("--resume", run, "--max-attempts", "20") == 2 and not b.driven
    assert b.last()["cases"][0]["blocked"]["kind"] == "uncertain" and b.last()["decision"]["verdict"] == "INCOMPLETE"


def test_a_careless_evaluator_scores_nothing(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch, change={C.packet["checks"][1]["check"]: lambda r: {**r, "verdict": "pass", "severity": ""}})
    assert b("--profile", "easy") == 2 and not b.driven and "calibration examples" in "\n".join(b.lines) and len(b.judge.asked) == 1


def test_a_changed_benchmark_is_not_continued(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    b("--profile", "easy", "--max-attempts", "4")
    run = b.run_id
    monkeypatch.setattr(review, "fingerprint", lambda: "another rubric")
    assert b("--resume", run, "--max-attempts", "18") == 2 and "rubric" in b.lines[-1]


def test_a_short_material_is_completed_when_the_evaluator_misses_something(tmp_path):
    seen, r = runner.rehearse(C, "H01")
    q, tries = r.questions[-1]["check"], []

    def unsure(row):
        tries.append(1)
        return {**row, "verdict": "insufficient", "quote": "", "severity": ""} if len(tries) == 1 else row
    who = standins.Evaluator(C, {q: unsure})
    graded = review.grade(contracts.reviewer(who), r)
    assert list(graded["first"]) == [r.questions[-1]["id"]] and len(who.asked) == 2 and len(who.asked[1]["checks"]) == 1
    assert "[f001]" not in json.dumps(who.asked[0]) and "[f001]" in json.dumps(who.asked[1])
