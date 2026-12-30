"""What the evaluator of the Context remake benchmark is asked, what it costs, and when a run stops for it. Stand-ins only."""
import json
import os
from types import SimpleNamespace

import pytest

from context_remake_fakes import Bench
from app import providers, remote_request
from app.cancel import CancelToken
from evaluations.context_remake import checks, contracts, corpus, lean, material, replay, reporting, review, runner, standins, usage
from evaluations.personal_model import harness

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def rules_hold(monkeypatch):
    monkeypatch.setattr(contracts, "main", lambda say=None: 0)            # they have a test of their own


def last(bench):
    return reporting.read(str(bench.reports()[-1]))


def reviewer(judge, tmp_path, **kw):
    return review.Reviewer(harness.Wire("t", {review.EVALUATOR: judge}, None, purposes=review.PURPOSES), str(tmp_path), "medium", **kw)


# ---------------------------------------------------------------- efficient and full

def test_efficient_and_full_decide_the_same_checks(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    short, full = Bench(tmp_path / "a", monkeypatch), None
    short("--profile", "smoke")
    full = Bench(tmp_path / "b", monkeypatch)
    full("--profile", "smoke", "--full-review")
    a, b = last(short), last(full)
    rows = lambda r: {(c["id"], x["id"]): (x["how"], x["state"], x["score"]) for c in r["cases"] for x in c["rows"]}  # noqa: E731
    assert rows(a) == rows(b) and (a["review"], b["review"]) == ("efficient", "full")
    looks = [{i["id"] for c in r["cases"] for i in c["blind"]} for r in (a, b)]
    skipped = [sum(len(c["skipped"]) for c in r["cases"]) for r in (a, b)]
    assert len(looks[0]) < len(looks[1]) and looks[0] <= looks[1] and skipped[0] > 0 and skipped[1] == 0
    assert not [r for c in a["cases"] for r in c["rows"] if r["state"] == "unresolved"]                     # skipped is not missing
    assert a["usage"]["evaluator"]["calls"] < b["usage"]["evaluator"]["calls"] / 1.8
    text = short.reports()[-1].read_text(encoding="utf-8")
    assert "skipped on purpose" in text and "Verdicts that decide points and are missing: **0**" in text and "a sample of" in text


def test_the_sample_exists_and_a_case_can_be_looked_into(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    cfg = runner.load_config("standard", setup_path=str(tmp_path / "live.toml"))
    assert {i.split(":")[0] for i in cfg["diagnostics"]} <= set(b.c.cases) and runner.forecast(b.c, runner.instances("standard", b.c.cases), cfg=cfg)["roles"]["review"][0] == len(cfg["diagnostics"])
    b("--case", "C02b")
    assert not last(b)["cases"][0]["blind"]
    b("--case", "C02b", "--inspect", "C02b")
    case = last(b)["cases"][0]
    assert case["blind"] and not case["skipped"]
    driven = list(b.driven)
    assert b("--rejudge", last(b)["run"], "--case", "C02b", "--full-review") in (0, 1) and b.driven == driven and last(b)["review"] == "full"
    assert b("--case", "C02b", "--inspect", "C09a") == 2 and "not among the cases" in b.lines[-1]


def test_a_planted_failure_is_found_without_looking_at_the_inputs(tmp_path, monkeypatch):
    invented = lambda reply: [{"quote": reply[:30], "reason": "Nothing says so.", "severity": "major"}]  # noqa: E731
    b = Bench(tmp_path, monkeypatch, change={"unsupported": invented})
    b("--case", "C06a")
    case = last(b)["cases"][0]
    assert case["claims"] and {x["severity"] for x in case["claims"]} == {"major"} and "Nothing says so." in b.reports()[-1].read_text(encoding="utf-8")


# ---------------------------------------------------------------- the requests

def test_an_answer_can_only_name_what_is_in_the_request():
    item = {"id": "x", "kind": "menu", "texts": {"menu": json.dumps({"message": "m", "menu": {"top level": {"A1": {}, "A2": {}}}})}}
    schema = review.input_schema("menu", list(item["texts"]), review._labels(item))["properties"]
    assert schema["choices"]["items"]["enum"] == ["A1", "A2"] and schema["cited"]["items"]["properties"]["id"]["enum"] == ["menu"]
    row = review.output_schema(["k1"], ["input", "reply"])["properties"]["verdicts"]["items"]["properties"]
    assert row["check"]["enum"] == ["k1"] and row["evidence"]["items"]["properties"]["id"]["enum"] == ["input", "reply"] and "satisfied" not in row
    for made, purpose in ((review.input_schema("request", ["a", "b"]), "review"), (review.input_schema("menu", ["menu"], ["A1"]), "review"), (review.output_schema(["k1", "k2"], ["a"], ["p"]), "judge"),
                          (review.output_schema([], ["a"]), "judge")):
        assert harness.purpose_of(made, review.PURPOSES) == purpose


class Answers:
    """An evaluator with prepared answers."""

    def __init__(self, *data):
        self.spec, self.data, self.asked = standins.Evaluator({}).spec, list(data), []

    def send(self, *, prompt, schema, **kw):
        self.asked.append(json.loads(prompt))
        answer = self.data.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return providers.RemoteResult(answer, "c")


def _verdict(check, quote):
    return {"check": check, "verdict": "pass", "quote": quote, "evidence": [], "reason": "So it says.", "severity": ""}


def _q(name, artifact, needs):
    return {"id": name, "check": name + "?", "artifact": artifact, "among": [artifact], "needs": needs, "parts": [], "kind": "state", "severity": "minor"}


def test_a_repair_sends_only_the_open_check_and_its_texts(tmp_path):
    item = {"artifacts": {"conversation": "I swam.", "note_1": "I swam today.", "overview_1": "Swimming goes well.", "on_file": "I like water."}, "replies": [], "settled": {},
            "checks": [_q("one", "note_1", ["conversation", "note_1"]), _q("two", "overview_1", ["overview_1", "on_file"])]}
    judge, rows = Answers({"verdicts": [_verdict("k1", "I swam today."), _verdict("k2", "It never said that.")]}, {"verdicts": [_verdict("k2", "Swimming goes well.")]}), []
    found = reviewer(judge, tmp_path, spent=rows.append).grade(item)
    assert set(found["verdicts"]) == {"one", "two"} and not found["defects"]
    assert set(judge.asked[1]["texts"]) == {"overview_1", "on_file"} and [c["check"] for c in judge.asked[1]["checks"]] == ["k2"]
    assert [r["part"] for r in rows] == ["first", "repair"] and rows[1]["chars"] < rows[0]["chars"] and all(r["usage"] is None or r["usage"].get("total_tokens") is None for r in rows)


def test_a_misquoted_passage_of_an_input_costs_no_second_call(tmp_path):
    judge = Answers({"class": "answerable", "action": "answer", "answer": "Yes.", "cited": [{"id": "request", "quote": "not there"}, {"id": "request", "quote": "I swam"}], "unknown": []})
    found = reviewer(judge, tmp_path).look({"id": "x", "kind": "request", "texts": {"request": "I swam."}})
    assert len(judge.asked) == 1 and found["dropped"] == 1 and [c["quote"] for c in found["cited"]] == ["I swam"]


def test_the_same_question_is_paid_for_once_unless_two_answers_are_wanted(tmp_path):
    item = {"artifacts": {"note_1": "I swam."}, "replies": [], "settled": {}, "checks": [_q("one", "note_1", ["note_1"])]}
    answer = {"verdicts": [_verdict("k1", "I swam.")]}
    ledger = runner.Ledger(str(tmp_path), "00000000-0000-4000-8000-000000000000")
    os.makedirs(os.path.join(ledger.folder, "jobs"))
    judge = Answers(answer, answer, answer)
    for name, memo, asked in (("one", True, 1), ("again", True, 1), ("again", False, 2)):
        found = reviewer(judge, tmp_path, memo=runner.Memo(ledger) if memo else None).grade({**item, "checks": [{**item["checks"][0], "id": name, "check": "one?"}]})
        assert found["verdicts"][name]["verdict"] == "pass" and len(judge.asked) == asked


def test_python_settles_only_what_is_word_for_word_the_same():
    q = {"artifact": "note_1", "same": "I gave the drill back on Friday."}
    assert material.same_words(q, {"note_1": "I gave the drill back on Friday\n(event date: 2026-03-06; recorded: 2026-03-07; filed in: Home)"})["verdict"] == "pass"
    for other in ("I gave the drill back.", "I gave the drill back on Friday, I think.", "I never gave the drill back on Friday."):
        assert material.same_words(q, {"note_1": other + "\n(2026-03-06)"}) is None
    assert material.same_words({"artifact": "note_1", "same": ""}, {"note_1": "\n("}) is None


def _overview_case(text, notes):
    """The material for one overview: {ID: text} and its question. `notes`: [(text, event date)], all of them older than the session."""
    stored = {f"o{i}": {"id": f"o{i}", "text": t, "event_date": d, "recorded_utc": "2026-03-09T09:00:00+00:00", "status": "confirmed", "context_ids": ["c"]} for i, (t, d) in enumerate(notes)}
    step = {"id": "s1.end", "do": "end", "reply": None, "closed": {}, "calls": [], "turns": [{"day": "2026-03-09", "time": "09:00", "role": "user", "text": "Hello."}], "observations": [], "summary": "", "structure": {},
            "overviews": [{"context_id": "c", "text": text, "sources": ["o0"]}], "after": {"contexts": {"c": {"name": "Rowing"}}, "observations": stored, "mentions": [], "links": {}}}
    reader = SimpleNamespace(asked=[{"id": "q", "step": "s1.end", "artifact": "s1.end.overview.1", "kind": "state", "check": "It holds.", "parts": []}], saved_at={}, key={}, ids={})
    item = material.outputs({"steps": [step], "calls": []}, reader)[0]
    return item["artifacts"], item["checks"][0]


def test_a_note_names_its_event_date_and_the_day_it_was_recorded():
    texts, q = _overview_case("I returned the boat.", [("I returned the boat yesterday.", "2026-03-08"), ("I sold the oar.", "")])
    assert "(event date: 2026-03-08; recorded: 2026-03-09;" in texts["on_file"] and "(event date: not known; recorded: 2026-03-09;" in texts["on_file"]
    assert q["written_on"] == "2026-03-09" and review._public(q)["written_on"] == "2026-03-09"
    assert "`event date` is the day a note tells of" in review.OUTPUT and "`recorded` only says when it was written down" in review.OUTPUT


def test_shortened_material_keeps_what_an_overview_can_be_checked_against():
    filler = [(f"Quartz {n} " + "zzz " * 30, "2025-10-02") for n in range(30)]
    notes = [("I row on Mondays.", "2026-01-05"), ("The jetty froze.", "2026-02-03"), *filler]
    texts, _ = _overview_case("I row on Mondays. Something happened in February.", notes)
    assert "The jetty froze." in texts["on_file"] and "Quartz" not in texts["on_file"] and "30 other notes" in texts["on_file"]
    assert _overview_case("I row on Mondays. Nothing says whether I won.", notes)[0]["on_file"].count("Quartz") == 30         # only all notes show that nothing says so


def test_missing_material_is_no_mistake_of_the_app():
    q = {"id": "k1", "artifact": "a", "parts": [], "kind": "state"}
    v = review.read_verdict({"verdict": "insufficient", "quote": "", "evidence": [], "reason": "Notes were left out.", "satisfied": [], "severity": ""}, q, {"a": "I row."})
    assert v["verdict"] == "insufficient"
    c = corpus.load()
    for verdict, state, stage in ((v, "unresolved", "material"), ({**v, "verdict": "fail"}, "scored", "extraction")):
        reader = checks.Reader(c.people[c.cases["C01a"]["person"]], c.cases["C01a"], c.keys["C01a"], {"arm": "people", "ids": {}, "steps": []}, {"C01a.s1.end.o": verdict})
        row = reader.ask("s1.end", "memory", "o", "It holds.", "overview_1")
        assert (row["state"], row["stage"]) == (state, stage)
    assert review.RUBRIC == "c3"


def test_the_app_instructions_keep_what_a_reply_can_be_checked_against():
    whole = next(v for v in vars(remote_request).values() if isinstance(v, str) and "nothing you were given tells" in v)
    short = material.rules(whole, "You capsized on 7 February.")
    assert len(short) < len(whole) * 0.7
    for rule in ("never invent a date", "say so and don't guess", "tells how things stood on its date", "Never say that it has been saved", "\"written down\" says when it was told"):
        assert rule in " ".join(short.split()), rule
    assert material.rules(whole, "The app shows it in the Session summary.") == whole and material.rules("Other instructions.", "Yes.") == "Other instructions."


# ---------------------------------------------------------------- the client

def test_the_lean_client_changes_the_instructions_and_nothing_that_protects(tmp_path):
    seen = {}

    class Runner:
        def run(self, args, stdin, *rest, **kw):
            seen.update(args=args, stdin=stdin)
            raise providers.ProviderError("unknown", "stop here")
    spec = standins.Evaluator({}).spec
    got = []
    for make in (providers.CodexAdapter, lean.LeanCodex):
        line = make(spec, runner=Runner(), exe="codex", schema_dir=str(tmp_path))
        with pytest.raises(providers.ProviderError):
            line.send(conversation_id=None, create=True, prompt="{}", system="Check it.", schema=review.output_schema(["k1"], ["a"]), cwd=str(tmp_path), token=CancelToken(), effort="medium")
        got.append(dict(seen))
    before, after = got
    assert "Check it." in before["stdin"] and "Check it." not in after["stdin"]
    named = next(a for a in after["args"] if a.startswith("model_instructions_file="))
    assert open(named.split('"')[1], encoding="utf-8").read() == "Check it."
    same = lambda args: [a for a in args if not a.endswith(".json")]  # noqa: E731 - the schema file has another name each time
    extra = lean.options(named.split('"')[1])
    assert after["args"][-1] == "-" and [a for a in same(after["args"][:-1])] == same(before["args"][:-1]) + extra and "read-only" in after["args"]


# ---------------------------------------------------------------- budgets

def test_what_was_not_reported_is_never_zero():
    row = lambda total, outcome="answered": {"kind": "reply", "part": "first", "chars": 4000, "estimate": 3500, "reserve": 4000, "outcome": outcome, "usage": total and {"input_tokens": total - 100, "total_tokens": total}}  # noqa: E731
    some = usage.summary([row(3000), row(None)], [], {}, 40)
    assert some["evaluator"]["total_tokens"] == 3000 and some["evaluator"]["without_usage"] == 1 and some["report_3"]["tokens"] is None
    none = usage.summary([row(None)], [], {}, 40)["evaluator"]
    assert none["total_tokens"] is None and none["average_input"] is None and reporting.tokens(none["total_tokens"]) == "not reported" and reporting.tokens(0) == "0"
    assert usage.summary([row(3000)], [], {}, 40)["report_3"]["tokens"] > 0.99 and usage.summary([row(3000)], [], {}, 4)["report_3"] is None
    b = usage.Budget(2, 10000, [row(None)])
    b.take(4000)
    b.settle(4000, [row(3000)])
    assert (b.used_calls, b.used_tokens) == (2, 7000) and pytest.raises(harness.BudgetExhausted, b.take, 1)


@pytest.mark.parametrize("option", (("--evaluator-calls", "9"), ("--evaluator-tokens", "40000")))
def test_a_used_up_budget_pauses_the_run_and_a_higher_one_continues_it(tmp_path, monkeypatch, option):
    b = Bench(tmp_path, monkeypatch)
    assert b("--profile", "smoke", *option) == 2 and not b.reports() and "budget" in " ".join(b.lines) and "--resume" in b.lines[-1]
    run_id, done, asked = b.run_id, list(b.driven), len(b.judge.asked)
    assert 0 < len(done) < 4 and (option[0] != "--evaluator-calls" or asked <= 9)
    assert b("--resume", run_id, option[0], "10000000") in (0, 1)
    r = last(b)
    assert r["run"] == run_id and len(b.driven) == len(set(b.driven)) == 4 and b.driven[:len(done)] == done and not r["problems"]
    kept = [json.dumps(x, sort_keys=True) for x in b.judge.asked]
    assert len(kept) == len(set(kept)) == r["usage"]["evaluator"]["calls"]                                  # nothing was judged twice


def test_a_subscription_at_its_limit_pauses_the_run_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr("evaluations.personal_model.harness.time.sleep", lambda s: None)
    b = Bench(tmp_path, monkeypatch)
    real, tries = b.judge.send, []

    def send(**kw):
        if len(b.driven) == 2:
            tries.append(1)
            raise providers.ProviderError("failed", "You've hit your usage limit. Try again later.")
        return real(**kw)
    b.judge.send = send
    assert b("--profile", "smoke") == 2 and not b.reports() and "reached its limit" in " ".join(b.lines) and len(b.driven) == 2 and len(tries) <= 4
    b.judge.send = real
    assert b("--resume", b.run_id) in (0, 1) and len(b.driven) == len(set(b.driven)) == 4
    e = last(b)["usage"]["evaluator"]
    assert e["failed"] == len(tries) and not [r for c in last(b)["cases"] for r in c["rows"] if r["state"] == "unresolved"]
    assert b("--resume", b.run_id, "--full-review") == 2 and "--rejudge" in b.lines[-1]


# ---------------------------------------------------------------- a recorded run once more

def test_a_replay_notices_a_lost_check_and_a_lost_passage(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    b("--case", "C02b")
    run_id, asked, files = last(b)["run"], len(b.judge.asked), sorted(tmp_path.rglob("*"))
    assert b("--replay", run_id, live=False) == 0, b.lines
    assert len(b.judge.asked) == asked and sorted(tmp_path.rglob("*")) == files
    report, whole = last(b), material.outputs
    monkeypatch.setattr(material, "outputs", lambda *a: [{**i, "checks": i["checks"][1:]} for i in whole(*a)])
    assert replay.look(run_id, str(tmp_path), report=report)["lost"]
    monkeypatch.setattr(material, "outputs", lambda *a: [{**i, "artifacts": {**i["artifacts"], "reply": "Something else.", "summary": "Else."}} for i in whole(*a)])
    assert replay.look(run_id, str(tmp_path), report=report)["gone"]


def test_a_long_section_keeps_what_an_overview_rests_on_and_says_what_it_leaves_out(tmp_path, monkeypatch):
    b = Bench(tmp_path, monkeypatch)
    b("--case", "C05a")
    x = last(b)["cases"][0]
    seen, case = b.ledger().load("case:" + x["id"]), b.c.cases["C05a"]
    reader = replay.checks.Reader(b.c.people[case["person"]], case, b.c.keys["C05a"], seen, None, None).run()
    step = next(s for s in seen["steps"] if s["do"] == "end" and s["overviews"])
    item = lambda: next(i for i in material.outputs(seen, reader) if i["id"] == step["id"])["artifacts"]  # noqa: E731
    whole = item()["on_file"].split("\n(")
    monkeypatch.setattr(material, "SECTION", 1)
    used = [seen["steps"][-1]["after"]["observations"][i]["text"] for w in step["overviews"] for i in w.get("sources") or () if i in step["after"]["observations"]]
    short = item()
    assert all(t in "\n".join(short.values()) for t in used) and len(short["on_file"].split("\n(")) <= len(whole)
