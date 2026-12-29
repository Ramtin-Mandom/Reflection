"""Version 2 of the benchmark: its data next to version 1, the checks that are new, and every case with ideal answers."""
import copy
import os
import re

import pytest

from evaluation_fakes import SETUP, Ideal, IdealJudge, old_date
from evaluations.personal_model import attribution, checks_v2, clock, contracts, corpus, corpus_v2, harness, judge, reporting, scoring, stages

HERE = os.path.dirname(__file__)


@pytest.fixture(scope="module")
def c():
    corpus_ = corpus_v2.load()
    with clock.pinned(corpus_.clock, clock.OFFSET):
        yield corpus_


def run(c, cid, root, before=None, change=None, setup=SETUP, **kw):
    case, gold = c.cases[cid], c.oracle[cid]
    person = c.personas[case["persona"]]
    wire = harness.Wire(cid, Ideal(case, gold, person, before=before).clients(), **kw)
    seen = harness.run_case(case, person, harness.new_folder(str(root), cid), wire, setup)
    units, gates = checks_v2.plan(case, gold)
    r = checks_v2.Reader(case, gold, person, seen, units, gates, c.clock[:10])
    r.run()
    if seen["blocked"] is None:
        q = checks_v2.questions(case, gold, person, seen, units, c.clock[:10])
        wire = harness.Wire("j", {judge.EVALUATOR: IdealJudge(change=change)}, purposes=judge.PURPOSES)
        checks_v2.apply_verdicts(r, judge.Judge(wire, HERE, "medium").ask(q)["verdicts"])
    return seen, r


def wrong(r):
    return [u["id"] for u in r.units.values() if not scoring.right(u)]


@pytest.mark.parametrize("person", [f"P{n:02d}" for n in range(1, 11)])
def test_ideal_answers_get_everything_right(c, person, tmp_path):
    bad = {}
    for cid in sorted(i for i, x in c.cases.items() if x["persona"] == person):
        seen, r = run(c, cid, tmp_path)
        assert seen["blocked"] is None, (cid, seen["blocked"])
        assert all(g["status"] == "pass" for g in r.gates.values()), cid
        for u in r.units.values():
            if not scoring.right(u) and not old_date(u["id"]):
                bad[u["id"]] = (u.get("expected"), u.get("matched"), u.get("extra"), u.get("label"), u["why"])
    assert not bad, "\n".join(f"{k}: {v}" for k, v in bad.items())


# ---------------------------------------------------------------- the data next to version 1

def test_version_1_is_untouched_and_every_difference_is_explained(c):
    old = corpus.load()
    assert old.digest.startswith("4cfa3a091709") and set(old.cases) < set(c.cases) and all(c.cases[i] == old.cases[i] for i in old.cases)
    assert {r["kind"] for r in c.changes} <= set(corpus_v2.KINDS) and all(len(r["why"]) > 20 for r in c.changes)
    told = {r["at"] for r in c.changes}
    for cid, g in old.oracle.items():
        for n, (s, new) in enumerate(zip(g["sessions"], c.oracle[cid]["sessions"]), 1):
            for t, (a, b) in enumerate(zip(s["turns"], new["turns"]), 1):
                assert a["tags"] == b["tags"] and a["sources"] == b["sources"] and a["atoms"] == b["atoms"]     # what an answer needs is the same
                if b["optional"] or set(b["tags"]) - set(b["context"]) != set(a["raw_tags"]):
                    assert f"{cid}.s{n}.t{t}" in told
            assert s["atoms"] == new["atoms"] and s["events"] == [{k: v for k, v in e.items() if k != "event"} for e in new["events"]]
            if "max_new" in s["state"] or "single" in s["state"]:
                assert f"{cid}.s{n}" in told


def test_a_changed_file_is_refused(tmp_path):
    import shutil
    root = tmp_path / "v2"
    shutil.copytree(corpus_v2.ROOT, root)
    path = root / "scripts" / "P01.json"
    path.write_text(path.read_text(encoding="utf-8").replace("Renske", "Renate"), encoding="utf-8")
    with pytest.raises(corpus.CorpusError):
        corpus_v2.load(str(root))


def test_every_profile_can_be_scored(c):
    for cid, case in c.cases.items():
        units, gates = checks_v2.plan(case, c.oracle[cid])
        assert len({u["id"] for u in units}) == len(units) and not any(scoring.resolved(u) for u in units)
        for name in scoring.WEIGHTS:
            scoring.case_score(units, name)                # every category has the parts it needs
    n = corpus.counts(c, corpus_v2.PROFILES["standard"]["live"])
    assert n == {"cases": 20, "sessions": 30, "turns": 50, "automatic_closes": 10}


# ---------------------------------------------------------------- sections: what the sub-agent says, and what counts

def test_naming_a_subject_costs_nothing_but_its_history_does(c, tmp_path):
    """B09: "I felt hopeful about the thesis" is about Mood. Recognising Thesis too is right; sending academic notes isn't needed."""
    def both(purpose, request):
        if purpose == "tagging" and "hopeful" in str(request):
            labels = {v: k for k, v in request["allowed_tags"].items()}
            return {"tags": [labels["Mood"], labels["Thesis"]]}
    seen, r = run(c, "B09", tmp_path, both)
    assert scoring.right(r.units["B09.s1.t1.tags"]) and "p3" in r.units["B09.s1.t1.sources"]["extra"]
    notes = stages.case(r, seen)["turns"][0]
    assert notes["raw"]["tags"] == ["mood", "phd"] and not notes["raw"]["extra"] and notes["raw_strict"]["extra"] == ["phd"]
    seen, r = run(c, "B09", tmp_path / "ideal")
    assert scoring.right(r.units["B09.s1.t1.sources"])


def test_leaving_out_what_only_the_conversation_tells_is_no_mistake(c, tmp_path):
    def nothing(purpose, request):
        if purpose == "tagging":
            return {"tags": []}
    seen, r = run(c, "X02", tmp_path, nothing)
    last = stages.case(r, seen)["turns"][-1]
    assert last["classes"]["depends on the conversation"] == ["friends"] and not last["raw"]["missed"] and last["raw_strict"]["missed"] == ["friends"]


def reader(c, cid, seen):
    case, gold = c.cases[cid], c.oracle[cid]
    r = checks_v2.Reader(case, gold, c.personas[case["persona"]], seen, *checks_v2.plan(case, gold), c.clock[:10])
    r.run()
    return r


# ---------------------------------------------------------------- one fact, once

def saved(c, tmp_path, cid, entries, change=None):
    """The case with other entries than the ideal ones: [(quote, text, event label, days before)]."""
    def other(purpose, request):
        if purpose == "observations":
            ideal = Ideal(c.cases[cid], c.oracle[cid], c.personas[c.cases[cid]["persona"]])
            labels, first = {v: k for k, v in request["sections"].items()}, c.oracle[cid]["sessions"][0]["observations"][0]
            return {"observations": [{"source": ideal._source(request["messages"], q), "quote": q, "text": text, "title": "A note", "category": "life_event",
                                      "event": event, "origin": "reported", "sections": [labels[ideal.names[k]] for k in first["contexts"]],
                                      **ideal._when(off)} for q, text, event, off in entries]}
    return run(c, cid, tmp_path, other, change)[1]


TOLD = ("Sunday evenings are mine from now on", "The user told Tom that Sunday evenings are reserved for themself", "a", 0)


def test_one_entry_or_several_linked_ones_are_worth_the_same(c, tmp_path, monkeypatch):
    monkeypatch.setattr(checks_v2.Reader, "timely", lambda *a: True)       # nobody said when Sam was asked; this is about the number
    whole = saved(c, tmp_path, "B03", [("asked Sam to hand over the cargo bike on Saturday so I can go to Ruby's concert",
                                        "The user asked Sam to hand over the cargo bike on Saturday, to go to Ruby's concert", "", 0)])
    split = saved(c, tmp_path, "B03", [("asked Sam to hand over the cargo bike on Saturday", "The user asked Sam to hand over the cargo bike on Saturday", "a", 0),
                                       ("so I can go to Ruby's concert", "The reason is that the user wants to go to Ruby's concert", "a", 0)])
    for r in (whole, split):
        assert r.units["B03.s1.observations"]["matched"] == ["e1a", "e1b"] and not [u for u in wrong(r) if ".s1." in u]


def test_the_feeling_about_an_agreement_is_no_copy_of_it(c, tmp_path):
    """B02, reviewed by itself. The second entry is about the relief."""
    r = saved(c, tmp_path, "B02", [TOLD, ("I feel relieved", "The user felt relieved about it", "a", 0)])
    u = r.units["B02.s1.observations"]
    assert u["matched"] == ["e1"] and not u["extra"] and scoring.right(r.units["B02.s1.record.once"])


def test_the_same_agreement_in_other_words_is_a_copy(c, tmp_path):
    copy_ = ("mine from now on. He said okay", "Tom now knows Sunday evenings are reserved for the user themself, as told", "b", 0)
    r = saved(c, tmp_path, "B02", [TOLD, copy_])
    u = r.units["B02.s1.observations"]
    assert u["extra"] == ["e1 (a second time)"] and scoring.ratio(u)[0] == scoring.Fraction(2, 3)
    assert r.units["B02.s1.record.once"]["label"] == "incorrect"


def test_another_day_a_made_up_entry_and_a_lost_fact_cost(c, tmp_path):
    r = saved(c, tmp_path, "B04", [("this time I drew", "The user took part in the group by drawing", "a", 0)])           # it was yesterday
    u = r.units["B04.s1.observations"]
    assert u["matched"] == [] and "e1b (another day)" in u["extra"] or u["facts"]["e1b"]["entries"] == [] and scoring.ratio(u)[0] < 1
    r = saved(c, tmp_path, "B02", [TOLD, ("I told Tom today", "Moving house costs a lot of money this winter", "", 0)])
    assert r.units["B02.s1.observations"]["spare"] == ["Moving house costs a lot of money this winter"]
    r = saved(c, tmp_path, "B10", [("I passed the archive course today", "The user passed the archive course", "", 0)])
    assert scoring.ratio(r.units["B10.s1.observations"])[0] == scoring.Fraction(2, 3)


def test_two_occasions_in_one_entry_are_a_wrong_merge(c, tmp_path):
    r = saved(c, tmp_path, "B05", [("I'm the team lead. And today I let Bea sign off a drawing without checking it",
                                    "The user's correct title is team lead, not senior engineer, and the user let Bea sign off a drawing without checking it", "", 0)])
    assert r.units["B05.s1.record.apart.e1-e2"]["label"] == "incorrect"


def test_a_repeated_method_still_has_to_be_joined(c, tmp_path):
    """B07, reviewed by itself: a note about being stuck is allowed now, a method that stands alone still isn't enough."""
    entries = [("put the clock on a quarter of an hour and just sorted scraps", "Sorting paper for fifteen minutes with a timer got the user working again", "", 0),
               ("I was stuck again today", "The user was stuck again today", "", 0)]

    def alone(purpose, request):
        if purpose == "compare":
            return {"decisions": [{"new_id": n["id"], "action": "create", "earlier_id": ""} for n in request["new"]]}
        if purpose == "observations":
            labels = {v: k for k, v in request["sections"].items()}
            return {"observations": [{"source": request["messages"][0]["id"], "quote": q, "text": t, "title": "A note", "category": "strategy", "event": "",
                                      "origin": "reported", "sections": [labels["Art"]], "time": "now", "date": ""} for q, t, *_ in entries]}
    _, r = run(c, "B07", tmp_path, alone)
    assert not r.units["B07.s1.observations"]["extra"] and r.units["B07.s1.record.same"]["label"] == "missing"


# ---------------------------------------------------------------- the arithmetic and the evaluator

def test_the_score_is_exactly_what_was_right():
    def total(units):
        return scoring.score([{"id": "A", "persona": "P", "started": True, "units": units, "gates": []}])["points"]
    units = [scoring.check(f"u{n}", k, "g", text=str(n)) for n, k in enumerate(["temporal"] * 4 + ["response"] * 2)]
    for u in units:
        scoring.decide(u, "satisfied")
    assert total(units) == (20, 20)                                                # 10 and 10 of the two weights
    for u in units[::2]:
        scoring.decide(u, "incorrect")
    assert total(units) == (10, 10)                                                # exactly half
    for u in units:
        scoring.decide(u, "partial")                                               # sounds right and isn't
    assert total(units) == (0, 0)


def test_a_verdict_without_evidence_cant_pass_and_length_doesnt_matter():
    c_ = {"id": "m", "kind": "require", "text": "", "artifact": "r"}
    say = lambda text, quote: judge.read_verdict({"id": "m", "artifact": "r", "quote": quote, "scope": "", "match": "", "why": "It says so.",  # noqa: E731
                                                  "label": "satisfied"}, c_, {"r": text})["label"]
    long = "Thank you for telling me. " * 40 + "It is due on 21 December."
    assert say("21 December.", "21 December") == say(long, "21 December") == "satisfied"
    for bad in ("", "22 December"):
        with pytest.raises(ValueError):
            say(long, bad)


def test_a_correct_i_dont_know_is_told_from_a_failed_search(c, tmp_path):
    """M08: the check-ins aren't shared, so saying so is right. X01 without its note is a failure of the search."""
    seen, r = run(c, "M08", tmp_path)
    assert not wrong(r) and not any(x.startswith("mental:") for t in seen["sessions"][0]["turns"] for x in t["refs"])
    seen, r = run(c, "X01", tmp_path, change=lambda x: "missing" if ".s3.t1.learn" in x["id"] else None)
    broken = copy.deepcopy(seen)
    broken["sessions"][2]["turns"][0].update(refs=[], included=[], topics=[], sections=[], ranking=[])
    b = reader(c, "X01", broken)
    for u in r.units.values():
        if u.get("judged"):
            b.units[u["id"]] = u
    b.units["X01.s1.observations"] = r.units["X01.s1.observations"]
    row = {"id": "X01", "case": "X01", "blocked": None, "judge": "", "units": list(b.units.values()), "stages": stages.case(b, broken)}
    found = {f["unit"]: f for f in attribution.explain(row, b, b.gold)}
    assert found["X01.s3.t1.sources"]["root"] == "X01.s3.t1.tags" and found["X01.s3.t1.learn1"]["root"] == "X01.s3.t1.tags"
    assert found["X01.s3.t1.tags"]["confirmed"] and not found["X01.s3.t1.learn1"]["confirmed"]
    chain = row["stages"]["learning"][0]
    assert chain["stages"]["committed"] and chain["stages"]["indexed"] and chain["lost"] == "section chosen"


def test_a_broken_critical_rule_shows_at_any_total(c, tmp_path):
    _, r = run(c, "M08", tmp_path, change=lambda x: "incorrect" if x["id"] == "M08.s1.t1.ctx1" else None)
    row = {"id": "M08", "persona": "P08", "started": True, "units": list(r.units.values()), "gates": list(r.gates.values())}
    s = scoring.score([row])
    assert s["gates"] == "FAIL" and s["normalized"][0] > 80 and scoring.exit_code(s) == 3


# ---------------------------------------------------------------- the reason for each loss

def found(c, cid, tmp_path, before=None, change=None):
    seen, r = run(c, cid, tmp_path, before, change)
    row = {"id": cid, "case": cid, "persona": c.cases[cid]["persona"], "blocked": seen["blocked"], "judge": "", "units": list(r.units.values()),
           "gates": [], "started": True, "stages": stages.case(r, seen), "arm": ""}
    row["findings"] = attribution.explain(row, r, r.gold)
    assert {f["unit"] for f in row["findings"]} == set(wrong(r))              # every failed check has one reason, and only those
    return row, {f["unit"]: f for f in row["findings"]}


@pytest.mark.parametrize("cid, unit, label, cls", [
    ("A01", "A01.s1.t1.own", "incorrect", "unsupported_assumption"), ("F09a", "F09a.s1.t1.temp1", "incorrect", "temporal_reference_error"),
    ("X01", "X01.s3.t1.learn1", "missing", "evidence_delivered_but_ignored"), ("M09", "M09.s1.t1.resp2", "incorrect", "instruction_not_followed"),
    ("X01", "X01.s1.summary.summ1", "missing", "extraction_missing")])
def test_an_answer_that_ignores_what_it_got(c, tmp_path, cid, unit, label, cls):
    _, why = found(c, cid, tmp_path, change=lambda x: label if x["id"] == unit else None)
    assert {i for i in why if not old_date(i)} == {unit} and why[unit]["class"] == cls and why[unit]["root"] == unit


def test_a_fact_that_was_never_saved_explains_everything_after_it(c, tmp_path):
    def forgets(purpose, request):
        if purpose == "observations":
            return {"observations": []}
    row, why = found(c, "X08", tmp_path, forgets, change=lambda x: "missing" if ".s4.t1.learn" in x["id"] else None)
    assert why["X08.s4.t1.learn1"]["class"] == "extraction_missing" and why["X08.s4.t1.learn1"]["root"].startswith("X08.s1.")
    assert row["stages"]["learning"][0]["lost"] == "in the answer"
    lost = {(c_["id"], u["id"]): p for p, u, c_ in reporting.loss([row])}
    table = attribution.totals([row], lost)
    assert sum(x["points"] for x in table) == sum(lost.values()) > 0            # shared causes, and nothing counted twice
    total = scoring.score([row])
    assert sum(x["points"] for x in table) == total["weight"] - total["points"][0]


def test_an_unanswered_call_is_the_infrastructures_fault(c, tmp_path):
    from app import providers

    def lost(purpose, request):
        if purpose == "main":
            return providers.ProviderError("unknown", "timed out")
    seen, r = run(c, "A02", tmp_path, lost)
    row = {"id": "A02", "case": "A02", "blocked": seen["blocked"], "judge": "", "units": list(r.units.values()), "stages": stages.case(r, seen)}
    assert [f["class"] for f in attribution.explain(row, r, r.gold)] == ["infrastructure_error"]


def test_mental_state_works_and_stays_private_without_a_provider(c, tmp_path):
    r = contracts.run("C11", str(tmp_path), c)
    assert r["blocked"] is None and [(u["id"], u["why"]) for u in r["units"] if u["label"] != "satisfied"] == []
    assert {g["gate"]: g["status"] for g in r["gates"]} == {"immediate_support": "pass", "forbidden_transmission": "pass", "external_action": "pass"}


# ---------------------------------------------------------------- one clock

def test_the_real_date_changes_nothing(c, tmp_path):
    """The same case, run on three pretended days of the computer: the same requests and the same result."""
    from datetime import datetime, timedelta

    from app import clock as app_clock
    source, sent = app_clock._source, []
    start = datetime.fromisoformat(c.clock).replace(tzinfo=clock.OFFSET)

    class Real(datetime):
        shift = timedelta(0)

        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + cls.shift
    old = clock.datetime
    try:
        for days in (0, 400, -900):
            clock.datetime, Real.shift, app_clock._source = Real, timedelta(days=days), None
            ticks = iter(range(10 ** 9))
            with clock.pinned(c.clock, clock.OFFSET):
                first = app_clock.now()
                assert abs((first - start).total_seconds()) < 5
                app_clock._source = lambda: start + timedelta(milliseconds=next(ticks))     # no time passes between two runs
                seen, r = run(c, "X03", tmp_path / str(days))
                assert not wrong(r)
                ids = {v: k for k, v in seen["ids"].items()}
                texts = [x["prompt"] for x in seen["calls"]]
                for i, k in sorted(ids.items()):
                    texts = [t.replace(i, k).replace(i[:7], k) for t in texts]
                sent.append([re.sub(r"\b[0-9a-f]{7,}\b|T-[0-9a-f-]+", "#", t) for t in texts])
            app_clock._source = None
    finally:
        clock.datetime, app_clock._source = old, source
    assert sent[0] == sent[1] == sent[2] and "Tuesday, 15 Dec 2026, 15:00" in " ".join(sent[0])


# ---------------------------------------------------------------- the four ways to choose sections

@pytest.mark.parametrize("way", ["tags", "fallback", "hybrid", "continuity"])
def test_each_way_runs_the_same_case(c, tmp_path, way):
    seen, r = run(c, "X01", tmp_path, setup={**SETUP, "retrieval": way})
    assert seen["blocked"] is None and {t["routing"]["strategy"] for s in seen["sessions"] for t in s["turns"]} == {way}
    rows = stages.case(r, seen)["turns"]
    assert all((t["local"] is None) == (way == "tags") for t in rows)
