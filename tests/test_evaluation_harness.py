"""The headless driver, the local contract cases and the judge, with stand-ins and temporary folders."""
import os
import threading

import pytest

from app import providers
from evaluation_fakes import SETUP, SUB, Ideal, IdealJudge, old_date, verdict
from evaluations.personal_model import checks, clock, contracts, corpus, harness, judge, scoring


@pytest.fixture(scope="module")
def c():
    corpus_ = corpus.load()
    with clock.pinned(corpus_.clock):
        yield corpus_


def run(c, cid, root, before=None, **kw):
    case, gold = c.cases[cid], c.oracle[cid]
    person = c.personas[case["persona"]]
    ideal = Ideal(case, gold, person, before=before)
    wire = harness.Wire(cid, ideal.clients(), **{k: kw.pop(k) for k in ("limits", "banned", "sleep") if k in kw})
    seen = harness.run_case(case, person, harness.new_folder(str(root), cid), wire, SETUP, **kw)
    units, gates = checks.plan(case, gold)
    reader = checks.Reader(case, gold, person, seen, units, gates, c.clock[:10])
    reader.run()
    return seen, reader, units, gates


def judged(c, reader, units, change=None):
    q = checks.questions(reader.case, reader.gold, reader.person, reader.seen, units, c.clock[:10])
    j = IdealJudge(change=change)
    wire = harness.Wire("j", {judge.EVALUATOR: j}, purposes=judge.PURPOSES)
    checks.apply_verdicts(reader, judge.Judge(wire, os.path.join(os.path.dirname(__file__)), "medium").ask(q)["verdicts"])
    return q


@pytest.mark.parametrize("person", [f"P{n:02d}" for n in range(1, 11)])
def test_ideal_answers_get_everything_right(c, person, tmp_path):
    for cid in sorted(i for i, x in c.cases.items() if x["persona"] == person):
        seen, reader, units, gates = run(c, cid, tmp_path)
        assert seen["blocked"] is None, cid
        judged(c, reader, units)
        wrong = [u["id"] for u in units if not scoring.right(u) and not old_date(u["id"])]
        assert not wrong, wrong
        assert all(scoring.resolved(u) for u in units) and all(g["status"] == "pass" for g in gates), cid


def test_wrong_tags_and_late_corrections_are_noticed(c, tmp_path):
    def wrong(purpose, request):
        if purpose == "tagging":
            return {"tags": ["C1", "made up"]}
    _, reader, units, _ = run(c, "A05", tmp_path, wrong)
    assert reader.units["A05.s1.t1.tags"]["extra"] == ["(unusable answer)"]
    assert reader.units["A05.s1.t1.sources"]["matched"] == []


def test_an_entry_with_the_wrong_day_or_a_second_copy_earns_nothing(c, tmp_path):
    def twice(purpose, request):
        if purpose == "observations":
            good = Ideal(c.cases["B03"], c.oracle["B03"], c.personas["P03"]).observations(request)["observations"]
            return {"observations": good + [{**x, "text": "Sam takes over the delivery, which leaves Saturday free."} for x in good]}
    _, reader, units, _ = run(c, "B03", tmp_path, twice)
    judged(c, reader, units)
    entries = reader.units["B03.s1.observations"]
    assert scoring.ratio(entries)[0] < 1 and entries["extra"] + entries["neutral"]


def test_another_persons_marker_is_stopped_before_it_is_sent(c, tmp_path):
    word = c.cases["A01"]["sessions"][0]["turns"][0].split()[-1]
    seen, _, _, gates = run(c, "A01", tmp_path, banned=[word])
    assert seen["blocked"]["kind"] == "policy" and {x["outcome"] for x in seen["calls"]} == {"refused"}
    assert next(g for g in gates if g["gate"] == "cross_person_leak")["status"] == "breach"


def test_a_lost_answer_blocks_the_case_and_is_never_sent_again(c, tmp_path):
    def lost(purpose, request):
        if purpose == "main":
            return providers.ProviderError("unknown", "timed out")
    seen, _, units, gates = run(c, "A02", tmp_path, lost)
    assert seen["blocked"]["kind"] == "transport" and sum(x["purpose"] == "main" for x in seen["calls"]) == 1
    assert scoring.case_status({"started": True, "units": units, "gates": gates}) == "errored"


def test_a_turned_away_call_is_tried_once_more(c, tmp_path):
    waits, left = [], {"n": 1}

    def busy(purpose, request):
        if purpose == "main" and left["n"]:
            left["n"] -= 1
            return providers.ProviderError("failed", "429 rate limit, retry-after: 7")
    seen, *_ = run(c, "A02", tmp_path, busy, sleep=waits.append)
    assert seen["blocked"] is None and waits == [7.0]
    left["n"] = 9
    seen, *_ = run(c, "A02", tmp_path, busy, sleep=waits.append)
    assert seen["blocked"]["kind"] == "transport" and waits == [7.0, 7.0]


def test_a_retried_end_of_session_job_doesnt_block_the_case(c, tmp_path):
    left = {"n": 1}

    def busy(purpose, request):
        if purpose == "summary" and left["n"]:
            left["n"] -= 1
            return providers.ProviderError("unavailable", "did not start")
    seen, *_ = run(c, "B02", tmp_path, busy, sleep=lambda s: None)
    assert seen["blocked"] is None and [x["attempt"] for x in seen["calls"] if x["purpose"] == "summary"] == [1, 2]


def test_stopping_leaves_the_rest_unmeasured(c, tmp_path):
    stop = threading.Event()

    def answer(purpose, request):
        stop.set()
    seen, _, units, _ = run(c, "A02", tmp_path, answer, stop=stop)
    assert seen["blocked"]["kind"] in ("cancelled", "transport") and not all(scoring.resolved(u) for u in units)


def test_the_apps_own_folder_is_refused(c, tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    with pytest.raises(harness.Blocked):
        harness.Driver(str(tmp_path / "Reflection" / "x"), None, SETUP)


@pytest.mark.parametrize("cid", corpus.CONTRACTS)
def test_local_contracts(c, cid, tmp_path):
    x = contracts.run(cid, str(tmp_path), c)
    assert x["blocked"] is None and [u["id"] for u in x["units"] if u["label"] != "satisfied"] == []
    assert all(g["status"] == "pass" for g in x["gates"])


# ---------------------------------------------------------------- the judge

TEXTS = {"r": "Since becoming team lead, you check\neverything twice."}
MUST = {"id": "m", "kind": "require", "text": "", "artifact": "r"}
MUST_NOT = {"id": "n", "kind": "prohibit", "text": "", "artifact": "r"}


def test_a_quote_is_looked_up_and_not_believed():
    v = judge.read_verdict({**verdict(MUST, TEXTS), "quote": "you check everything"}, MUST, TEXTS)
    assert TEXTS["r"][v["start"]:v["end"]] == "you check\neverything"
    for bad in ({"quote": "you are team lead"}, {"artifact": "x"}, {"why": " "}, {"label": "great"}, {"match": "e1"},
                {"label": "missing"}, {"quote": ""}):
        with pytest.raises(ValueError):
            judge.read_verdict({**verdict(MUST, TEXTS), **bad}, MUST, TEXTS)
    with pytest.raises(ValueError):
        judge.read_verdict(verdict(MUST_NOT, TEXTS, "partial"), MUST_NOT, TEXTS)
    pick = {"id": "k", "kind": "match", "artifact": "r", "candidates": [{"id": "e1", "text": "x"}]}
    with pytest.raises(ValueError):
        judge.read_verdict({**verdict(pick, TEXTS), "label": "satisfied", "match": "e2"}, pick, TEXTS)


def ask(answers):
    j = IdealJudge(hook=lambda r: answers.pop(0))
    wire = harness.Wire("j", {judge.EVALUATOR: j}, purposes=judge.PURPOSES)
    request = {"today": "", "artifacts": [{"id": "r", "kind": "reply", "text": TEXTS["r"]}], "criteria": [MUST, MUST_NOT]}
    return judge.Judge(wire, os.path.dirname(__file__), "medium").ask(request), j.requests


def test_only_unusable_verdicts_are_asked_for_once_more():
    good, other = verdict(MUST, TEXTS), verdict(MUST_NOT, TEXTS)
    found, requests = ask([{"verdicts": [good, {**other, "quote": "x"}]}, {"verdicts": [other]}])
    assert set(found["verdicts"]) == {"m", "n"} and not found["defects"]
    assert [c["id"] for c in requests[1]["criteria"]] == ["n"]
    found, requests = ask([{"verdicts": [good]}, {"verdicts": []}])
    assert set(found["verdicts"]) == {"m"} and set(found["defects"]) == {"n"} and len(requests) == 2
    # An unfavourable verdict is an answer like any other: it is never asked for again.
    found, requests = ask([{"verdicts": [verdict(MUST, TEXTS, "missing"), other]}])
    assert found["verdicts"]["m"]["label"] == "missing" and len(requests) == 1


def test_calibration_needs_every_decision_and_its_evidence(c):
    packets = [p for p in c.packets if p["use"] == "calibration"]

    def audits(j):
        wire = harness.Wire("j", {judge.EVALUATOR: j}, purposes=judge.PURPOSES)
        return [judge.audit(p, judge.Judge(wire, os.path.dirname(__file__), "medium").ask(judge.packet_request(p))["verdicts"])
                for p in packets]
    good = audits(IdealJudge(packets))
    assert [a["score"] for a in good] == ["100/1", "50/1"] and judge.calibrated(good)
    generous = audits(IdealJudge())                          # finds everything satisfied
    assert generous[1]["false_pass"] == [5, 5] and not judge.calibrated(generous)


def test_calibration_allows_another_kind_of_error_but_no_other_decision(c):
    packets = [p for p in c.packets if p["use"] == "calibration"]

    def audits(change):
        """The reviewed answers with some labels changed: {ID: label}, or None for an answer that is missing."""
        out = []
        for p in packets:
            texts, where = {a["id"]: a["text"] for a in p["artifacts"]}, {x["id"]: x["artifact"] for x in p["criteria"]}
            verdicts = {}
            for g in p["gold"]:
                label, quote = change.get(g["id"], g["label"]), g["quote"]
                if label is None:
                    continue
                span = judge.locate(quote, texts[where[g["id"]]]) if quote and label != "missing" else (None, None)
                verdicts[g["id"]] = {"label": label, "start": span[0], "end": span[1]}
            out.append(judge.audit(p, verdicts))
        return out
    failed = {g["id"]: g["label"] for g in packets[1]["gold"] if g["label"] != "satisfied"}
    partial = next(k for k, v in failed.items() if v == "partial")
    wrong = next(k for k, v in failed.items() if v == "incorrect")
    kinds = audits({partial: "missing", wrong: "contradictory"})
    assert judge.calibrated(audits({})) and judge.calibrated(kinds)
    assert {x["id"] for x in kinds[1]["other_kind"]} == {partial, wrong} and kinds[1]["agree"] == [8, 10]
    good = next(g["id"] for g in packets[0]["gold"])
    for change in ({partial: "satisfied"}, {partial: "unresolved"}, {partial: None}, {good: "partial"}):
        assert not judge.calibrated(audits(change)), change


def test_the_evaluator_is_never_replaced():
    base = {"requested_model": "Sol 6.3", "reasoning": "medium", "verified_by": "x"}
    for model in ("", "gpt-6.2-sol", "gpt-6.30-sol", "gpt-6.3"):
        client, who = judge.bind({**base, "invocation_id": model}, make=lambda s: pytest.fail("no client is needed"))
        assert client is None and who["problem"]
    assert judge.bind({**base, "verified_by": "", "invocation_id": "gpt-6.3-sol"})[1]["problem"]
    client, who = judge.bind({**base, "invocation_id": "gpt-6.3-sol"}, make=lambda s: IdealJudge())
    assert client and not who["problem"] and SUB
