"""Whole runs of the Context remake benchmark with stand-ins: the command, its report, continuing, judging again and comparing."""
import json
import os

import pytest

from context_remake_fakes import Bench
from evaluations.context_remake import contracts, scoring
from evaluations.personal_model import reporting as old_reports

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def rules_hold(monkeypatch):
    monkeypatch.setattr(contracts, "main", lambda say=None: 0)            # they have a test of their own


def last(bench):
    from evaluations.context_remake import reporting
    return reporting.read(str(bench.reports()[-1]))


def test_without_live_nothing_is_sent_or_written(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    for argv in ((), ("--profile", "smoke"), ("--profile", "holdout"), ("--live", "--forecast")):
        assert b(*argv, live=False) == 0 and "Nothing was sent" in b.lines[-1]
    assert not b.driven and not b.judge.asked and not b.reports() and [p.name for p in tmp_path.iterdir()] == ["live.toml"]
    monkeypatch.setattr(contracts, "main", lambda say=None: 1)
    assert b("--profile", "smoke") == 2 and "a local rule doesn't hold" in b.lines[-1] and not b.driven


def test_smoke_runs_to_a_report_within_its_forecast(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    code = b("--profile", "smoke")
    r = last(b)
    sends = b.ledger(r["run"]).sends()
    assert code in (0, 1) and len(r["cases"]) == 4 and r["final"] and not r["problems"]
    assert len(sends) == sum(a["calls"] for a in r["attempts"].values()) <= r["forecast"]["most"] and len(sends) <= r["forecast"]["expected"] * 1.1
    s = scoring.summary(r["cases"])
    assert s["low"] == s["high"] > 90 and set(s["gates"].values()) == {"passed"}
    text = b.reports()[-1].read_text(encoding="utf-8")
    assert "haven't been reviewed by anybody else" in text and str(tmp_path) not in text and "live.toml" not in text
    inputs = [i for i, x in enumerate(b.judge.asked) if "kind" in x]
    assert inputs and all("The reply" not in json.dumps(b.judge.asked[i]) for i in inputs)


def test_reports_are_numbered_without_touching_the_older_benchmark(tmp_path, monkeypatch):
    before = {p: os.stat(p).st_mtime_ns for p in _files(old_reports.REPORTS)}
    b = Bench(tmp_path, monkeypatch)
    for _ in range(2):
        b("--case", "C02b")
    first, second = b.reports()
    assert first != second and first.read_text(encoding="utf-8") != second.read_text(encoding="utf-8")
    kept = first.read_bytes()
    runs = [r["run"] for r in map(_read, (first, second))]
    asked = len(b.judge.asked)
    assert b("--compare", *runs, live=False) == 0 and "0 better, 0 worse" in "\n".join(b.lines) and len(b.judge.asked) == asked
    assert first.read_bytes() == kept and {p: os.stat(p).st_mtime_ns for p in _files(old_reports.REPORTS)} == before


def _files(folder):
    return [os.path.join(r, n) for r, _, names in os.walk(folder) for n in names]


def _read(path):
    from evaluations.context_remake import reporting
    return reporting.read(str(path))


def interrupted(bench, *argv, after=2):
    """A run the user stops while the evaluator looks at case number `after`. Returns its ID."""
    real = bench.judge.send

    def send(**kw):
        if len(bench.driven) == after:
            raise KeyboardInterrupt
        return real(**kw)
    bench.judge.send = send
    assert bench(*argv) == 2 and not bench.reports() and "Not finished" in bench.lines[-1]
    bench.judge.send = real
    return bench.run_id


def test_an_interrupted_run_goes_on_and_runs_no_case_twice(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    run_id = interrupted(b, "--profile", "smoke")
    done = list(b.driven)
    assert b("--resume", run_id) in (0, 1)
    assert b.driven[:2] == done and len(b.driven) == len(set(b.driven)) == 4 and len(b.reports()) == 1
    assert last(b)["run"] == run_id and b("--resume", run_id) == 2 and "finished" in b.lines[-1]


def test_a_call_whose_answer_never_came_closes_its_case_and_is_not_sent_again(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    run_id = interrupted(b, "--profile", "smoke")
    third = b.ledger(run_id).plan()["planned"][2]["id"]
    b.ledger(run_id).note("sent", attempt="lost", case="case:" + third, purpose="main", provider="x")      # what a crash during the call leaves
    assert b("--resume", run_id) == 2
    r = last(b)
    case = next(x for x in r["cases"] if x["id"] == third)
    assert case["blocked"]["kind"] == "uncertain" and third not in b.driven and len(b.driven) == 3
    assert not [s for s in b.ledger(run_id).sends() if s["case"] == "case:" + third and s["attempt"] != "lost"]
    s = scoring.summary(r["cases"])
    assert s["low"] < s["high"] and "unknown" in s["gates"].values()                                     # unknown, and neither right nor wrong


def test_a_run_is_not_continued_with_other_cases(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    run_id = interrupted(b, "--profile", "smoke")
    monkeypatch.setattr("evaluations.context_remake.review.fingerprint", lambda: "another rubric")
    assert b("--resume", run_id) == 2 and "rubric" in b.lines[-1] and len(b.driven) == 2


def test_judging_again_calls_the_evaluator_only(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    b("--case", "C02b")
    first, asked, driven = last(b), len(b.judge.asked), list(b.driven)
    assert b("--rejudge", first["run"]) in (0, 1)
    again = last(b)
    kinds = {s["purpose"] for s in b.ledger(again["run"]).sends()}
    assert b.driven == driven and len(b.judge.asked) > asked and again["mode"] == "rejudge" and again["parent"] == first["run"]
    assert kinds and not kinds & {"main", "selecting", "summary", "observations"} and len(b.reports()) == 2


def test_a_careless_evaluator_starts_no_case(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    b.judge.gold = {}
    assert b("--profile", "smoke") == 2 and not b.driven and "calibration" in " ".join(b.lines)
    assert "the evaluator said pass. It says so." in b.reports()[-1].read_text(encoding="utf-8")            # its reason, to see who is right


def test_a_wrong_answer_and_a_missed_choice_show_up_with_their_place(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch, faults={("s1.t1", "selecting"): lambda a, r: {**a, "primary": [], "secondary": [], "inspect_children": []}})
    assert b("--case", "C06a") == 1
    case = last(b)["cases"][0]
    assert case["diagnosis"]["first"]["stage"] == "selector" and case["diagnosis"]["others"]
    assert "The selector's choice" in b.reports()[-1].read_text(encoding="utf-8")
