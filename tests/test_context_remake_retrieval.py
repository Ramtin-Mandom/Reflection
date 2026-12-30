"""The retrieval profile: it asks the sub-agent for sections and nobody for anything else. Stand-ins only, nothing is sent."""
import json
import re

import pytest

from app import providers, selector
from evaluations.context_remake import __main__ as cli
from evaluations.context_remake import contracts, corpus, driver, retrieval_only, runner, standins
from evaluations.personal_model import harness

pytestmark = pytest.mark.integration
SETUP = f'[roles.main]\nprovider = "{standins.MAIN}"\n[roles.sub]\nprovider = "{standins.SUB}"\neffort = "low"\n'


class Chooser:
    """Stands for the real sub-agent. Like it, it has nothing but the request: it takes the sections that share the most words with the message."""

    def __init__(self, spec, fail=None):
        self.spec, self.fail, self.got = spec, fail, []

    def check(self):
        return providers.Availability(True, "", "stand-in", efforts=("low",))

    def send(self, *, prompt, system, schema, **kw):
        self.got.append({"prompt": prompt, "system": system, "schema": schema})
        if self.fail:
            raise self.fail
        r = json.loads(prompt)
        stem = lambda t: {w[:5] for w in re.findall(r"\w{4,}", t.casefold())}  # noqa: E731
        cards = {k: c for g in r["menu"].values() for k, c in g.items()}
        fit = {k: len(stem(r["message"]) & stem(" ".join(map(str, c.values())))) for k, c in cards.items()}
        best = [k for k in sorted(fit, key=lambda k: -fit[k]) if fit[k]][:2]
        return providers.RemoteResult({"primary": best[:1], "secondary": best[1:], "inspect_children": [k for k in best if "has" in cards[k]], "evidence": "earlier", "something_new": False}, "c")


@pytest.fixture
def bench(tmp_path, monkeypatch):
    (tmp_path / "live.toml").write_text(SETUP, encoding="utf-8")
    monkeypatch.setattr(contracts, "main", lambda say=None: 0)            # they have a test of their own

    def never(*a, **k):
        raise AssertionError("an evaluator was about to be made")
    monkeypatch.setattr(runner.review, "bind", never)
    monkeypatch.setattr(runner.base, "preflight", never)
    monkeypatch.setattr(runner.base.judge, "bind", never)

    class Bench:
        made, lines, fail = [], [], None

        def __call__(self, *argv):
            self.lines, self.made = [], []

            def client(spec, folder):
                self.made.append(Chooser(spec, self.fail))
                return self.made[-1]
            return cli.main(["--profile", "retrieval", *argv], reports=str(tmp_path / "reports"), work=str(tmp_path), say=self.lines.append, client=client, bind=never)

        def result(self):
            text = sorted((tmp_path / "reports_retrieval").glob("*.md"))[-1].read_text(encoding="utf-8")
            return text, json.loads(re.search(r"```json\n(.*)\n```", text)[1])
    return Bench()


def test_without_live_it_only_forecasts(bench, tmp_path):
    assert bench() == 0 and not bench.made
    text = "\n".join(bench.lines)
    assert "Nothing was sent" in text and "Evaluator: 0 calls" in text and "Main agent: 0 calls" in text and "10 cases" in text
    assert bench("--live", "--forecast") == 0 and not bench.made and not (tmp_path / "reports_retrieval").exists() and not (tmp_path / retrieval_only.TEST).exists()


def test_a_run_asks_the_sub_agent_for_sections_and_nobody_for_anything_else(bench, tmp_path):
    assert bench("--live", "--case", "C08a", "--case", "C06d") == 0, bench.lines
    assert [m.spec.id for m in bench.made] == [standins.SUB]              # the only client that was made
    got = bench.made[0].got
    assert got and all(g["system"] == selector.SYSTEM and harness.purpose_of(g["schema"], driver.PURPOSES) == "selecting" for g in got)
    text, result = bench.result()
    assert "This is no score of the benchmark" in text and result["sends"] == len(got) == sum(x["calls"] for x in result["cases"])
    sent = [json.loads(x) for x in next((tmp_path / retrieval_only.TEST).glob("*/sends.jsonl")).read_text(encoding="utf-8").splitlines()]
    assert {x["purpose"] for x in sent if x["kind"] == "sent"} == {"selecting"}
    assert not (tmp_path / "context_remake").exists() and not (tmp_path / "reports").exists()       # nothing among the full runs
    after_split = next(x for x in result["cases"] if x["case"] == "C08a" and x["strategy"] == "local")
    assert not after_split["blocked"] and [p["step"] for p in after_split["steps"]] == ["s2.t1", "s3.t1"] and after_split["calls"] == 0


def test_the_sub_agent_never_sees_the_answer_key(bench):
    c = corpus.load()
    assert bench("--live", "--case", "C06d", "--case", "C07a", "--case", "C10a", "--depths", "normal") == 0
    said = " ".join(g["prompt"] + g["system"] + json.dumps(g["schema"]) for g in bench.made[0].got)
    for i in ("C06d", "C07a", "C10a"):
        for e in c.keys[i].values():
            for x in (*(f["say"] for f in e.get("facts", ())), *(f["claim"] for f in e.get("forbid", ()))):
                assert x not in said
        for n in c.people[c.cases[i]["person"]]["notes"]:                 # nor what a note says
            assert n["text"][:40] not in said


def test_whatever_else_is_asked_stays_with_the_stand_ins():
    c = corpus.load()
    fixture, real = retrieval_only.Fixture(c.people[c.cases["C08a"]["person"]], c.cases["C08a"], c.keys["C08a"]), Chooser(providers.spec(standins.SUB))
    client = standins.Client(standins.SUB, fixture)
    fixture.answer = lambda purpose, prompt, conversation: {"by": purpose}
    measured = {"now": True}
    sub = retrieval_only.SubAgent(client, real, lambda: measured["now"])
    ask = {"conversation_id": None, "create": True, "prompt": json.dumps({"message": "x", "menu": {}}), "cwd": "", "token": None}
    for schema, purpose in driver.PURPOSES:
        if purpose != "selecting":
            assert sub.send(**ask, system="", schema=schema).data == {"by": purpose}
    measured["now"] = False
    assert sub.send(**ask, system=selector.SYSTEM, schema=selector.SCHEMA).data == {"by": "selecting"} and not real.got        # a message that only fills in
    measured["now"] = True
    with pytest.raises(retrieval_only.NotAllowed):
        sub.send(**ask, system="Judge this.", schema=selector.SCHEMA)
    assert not real.got
    sub.send(**ask, system=selector.SYSTEM, schema=selector.SCHEMA)
    assert len(real.got) == 1


@pytest.mark.parametrize("flag", [("--judge-twice",), ("--full-review",), ("--rejudge", "x"), ("--replay", "3"), ("--evaluator-calls", "3"), ("--arms", "people")])
def test_what_belongs_to_the_evaluator_is_refused(bench, flag):
    assert bench("--live", *flag) == 2 and "Not run" in bench.lines[-1] and not bench.made


def test_paired_runs_differ_in_nothing_but_the_strategy():
    c = corpus.load()
    planned = retrieval_only.instances(c, repeats=2)
    groups = {}
    for x in planned:
        groups.setdefault((x["case"], x["depth"], x["rep"]), []).append(x)
    assert len(c.cases) - len(retrieval_only.applicable(c)) == 2 and len({x["case"] for x in planned}) == 10
    for (case, _, rep), rows in groups.items():
        assert {x["arm"] for x in rows} == {c.cases[case]["arm"]} and {x["strategy"] for x in rows} == ({"staged", "compact", "local"} if rep == 1 else {"staged", "compact"})
        assert [x["id"] for x in planned[planned.index(rows[0]):][:len(rows)]] == [x["id"] for x in rows]
    assert not any("context_links" in how for _, how in retrieval_only.STRATEGIES.values())
    assert len({rows[0]["strategy"] for rows in groups.values()}) > 1
    assert len({x["case"] for x in retrieval_only.instances(c, all_cases=True)}) == 38
    with pytest.raises(runner.ConfigError):
        retrieval_only.instances(c, only=("C09b",))                       # nothing in it can be checked without an evaluator


def test_a_timeout_is_told_from_another_failure_and_a_broken_connection_is_no_result(bench, tmp_path):
    bench.fail = providers.ProviderError("unknown", "no answer in time", timed_out=True)
    assert bench("--live", "--case", "C07a", "--depths", "normal", "--strategies", "staged,local") == 0, bench.lines
    _, result = bench.result()
    by = {x["strategy"]: x["steps"][0] for x in result["cases"]}
    assert by["staged"]["timeout"] and by["staged"]["failed"] == 0 and not by["local"]["timeout"] and by["local"]["asked"] == 0
    bench.fail = providers.ProviderError("failed", "signed out")
    assert bench("--live", "--case", "C07a", "--strategies", "staged") == 2 and "Not finished" in bench.lines[-1]
    assert len(list((tmp_path / "reports_retrieval").glob("*.md"))) == 1
    run = next(x.split()[-1] for x in bench.lines if x.startswith("Run "))
    bench.fail = None
    assert bench("--live", "--resume", run) == 0 and len(list((tmp_path / "reports_retrieval").glob("*.md"))) == 2


def _run(strategy, delivered, irrelevant=0, needless=0, blocked="", violations=(), seconds=2.0):
    step = {"facts": 2, "delivered": delivered, "right": True, "irrelevant": irrelevant, "needless": needless, "seconds": seconds}
    return {"case": "C01a", "depth": "normal", "strategy": strategy, "blocked": blocked, "violations": list(violations), "steps": [step]}


@pytest.mark.parametrize("a, b, won, why", [
    (_run("a", 2, irrelevant=3), _run("b", 1), 1, "facts delivered"), (_run("a", 1), _run("b", 1), 0, "the same"), (_run("a", 1, needless=1), _run("b", 1), -1, "needless"),
    (_run("a", 2, violations=["x"]), _run("b", 0), -1, "permission"), (_run("a", 2), _run("b", 0, blocked="lost"), None, "broke off"), (_run("a", 1, seconds=1), _run("b", 1, seconds=9), 0, "the same"),
])
def test_what_makes_a_strategy_win(a, b, won, why):
    found = next(iter(retrieval_only.grouped([a, b]).values()))
    assert (v := retrieval_only.verdict(found["a"], found["b"]))[0] == won and why in v[1]


def test_strategies_meet_at_one_depth_and_depths_within_one_strategy():
    cases = [{**_run(s, n), "depth": d} for s, d, n in (("staged", "normal", 0), ("staged", "deep", 1), ("compact", "normal", 1), ("compact", "deep", 1))]
    rows, sums = retrieval_only._duels(cases)
    assert [r[1:4] for r in rows] == [("normal", "staged / compact", "**compact**"), ("deep", "staged / compact", "tie"), ("staged", "normal / deep", "**deep**"), ("compact", "normal / deep", "tie")]
    assert sums[0] == ("staged against compact", "normal", 0, 1, 0, 0)


def test_the_95th_percentile_of_few_values_is_the_largest():
    assert retrieval_only.percentile([1, 5, 2], .95) == 5 and retrieval_only.percentile(range(1, 101), .95) == 95 and retrieval_only.percentile([], .95) is None


def test_the_other_profiles_do_not_take_its_options(tmp_path):
    lines = []
    assert cli.main(["--strategies", "compact"], work=str(tmp_path), say=lines.append) == 2 and "belong to --profile retrieval" in lines[0]
