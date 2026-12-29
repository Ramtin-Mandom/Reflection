"""How the benchmark follows a stated fact: where it was lost, what an answer rested on, and what the notes were worth."""
import copy
import json

import pytest

from evaluations.personal_model import attribution, clock, compare, corpus_v2, efficiency, integrity, lifecycle, reporting, scoring, stages
from test_evaluation_v2 import reader, run


@pytest.fixture(scope="module")
def c():
    corpus_ = corpus_v2.load()
    with clock.pinned(corpus_.clock, clock.OFFSET):
        yield corpus_


def case(c, tmp_path, cid, change=None, judged=None, sent=None):
    """(row with findings, reader, seen) of a case whose observations are changed on the way out of the sub-agent."""
    from evaluation_fakes import Ideal
    ideal = Ideal(c.cases[cid], c.oracle[cid], c.personas[c.cases[cid]["persona"]])

    def before(purpose, request):
        if purpose == "observations" and change:
            return change(ideal.observations(request)["observations"], request)
    seen, r = run(c, cid, tmp_path, before, judged)
    if sent:
        seen = copy.deepcopy(seen)
        sent(seen)
        fresh = reader(c, cid, seen)
        fresh.units.update({k: u for k, u in r.units.items() if u.get("judged") or not scoring.resolved(fresh.units[k])})
        r = fresh
    row = {"id": cid, "case": cid, "persona": c.cases[cid]["persona"], "blocked": seen["blocked"], "judge": "", "units": list(r.units.values()), "gates": [],
           "started": True, "arm": "", "stages": stages.case(r, seen), "integrity": integrity.case(r, seen), "evidence": efficiency.case(r, seen)}
    row["findings"] = attribution.explain(row, r, r.gold)
    return row, r, seen


UNANSWERED = lambda u: "missing" if ".s2.t1.learn" in u["id"] else None  # noqa: E731


def each(**kw):
    return lambda found, request: {"observations": [{**o, **kw} for o in found]}


# ---------------------------------------------------------------- where a fact was lost

@pytest.mark.parametrize("change, stage, cls", [
    (lambda found, r: {"notes": []}, "schema", ("schema_invalid", "provider_output_malformed")),
    (lambda found, r: {"observations": []}, "in the answer", "extraction_missing"),
    (each(sections=["Gardening"]), "references", "reference_resolution_failed"),
    (each(category="weather"), "validated", "validation_rejected")])
def test_the_first_loss_is_named_and_nothing_after_it_is_claimed(c, tmp_path, change, stage, cls):
    row, _, _ = case(c, tmp_path, "B02", change, UNANSWERED)
    chain = row["stages"]["learning"][0]
    assert chain["lost"] == stage and chain["class"] in cls
    at = stages.LEARNING.index(stage)
    assert all(chain["stages"][s] is None for s in stages.LEARNING[at + 1:-1]) and all(chain["stages"][s] for s in stages.LEARNING[:at] if stage != "schema" or s != "in the answer")
    assert chain["usage"] not in (stages.USED, stages.UNUSED, stages.WRONG)       # it never had this evidence
    # One cause for all the points: what follows from it is linked to it and never counted again.
    learn = next(f for f in row["findings"] if ".s2.t1.learn" in f["unit"])
    assert learn["class"] in cls and ".s1." in learn["root"]
    lost = {(x["id"], u["id"]): p for p, u, x in reporting.loss([row])}
    assert sum(x["points"] for x in attribution.totals([row], lost)) == sum(lost.values()) > 0


def test_a_name_instead_of_a_label_costs_nothing_and_is_counted(c, tmp_path):
    row, _, _ = case(c, tmp_path, "B02", lambda found, r: {"observations": [{**o, "sections": [r["sections"][s] for s in o["sections"]]} for o in found]})
    s = integrity.summary([row])
    assert row["findings"] == [] and s["canonical"] == [0, 1] and s["by_name"] == s["normalized"] == 1 and s["lost"] == 0
    assert row["stages"]["learning"][0]["lost"] == ""


def test_one_good_and_one_unknown_section_keeps_the_note_and_says_so(c, tmp_path):
    row, _, _ = case(c, tmp_path, "B02", lambda found, r: {"observations": [{**o, "sections": [*o["sections"], "Gardening"]} for o in found]})
    s = integrity.summary([row])
    assert s["partial"] == 1 and s["lost"] == 0 and s["persisted"] == [1, 1] and "partial_section_resolution" in s["reasons"]


def test_a_write_or_an_index_that_failed_is_the_apps_loss(c, tmp_path):
    def unwritten(seen):
        for s in seen["sessions"]:
            for snap in ("before", "after"):
                if s[snap]:
                    s[snap]["observations"] = {k: o for k, o in s[snap]["observations"].items() if "Sunday" not in o["text"]}
        seen["sessions"][0]["end"]["observations"] = []
        turn = seen["sessions"][1]["turns"][0]
        turn.update(refs=[], included=[], sections=[], ranking=[])
    row, _, _ = case(c, tmp_path, "B02", None, UNANSWERED, unwritten)
    chain = row["stages"]["learning"][0]
    assert chain["lost"] == "committed" and chain["class"] == "persistence_failed" and integrity.summary([row])["by_app"] == 1

    def unindexed(seen):
        s = seen["sessions"][1]
        new = set(seen["sessions"][0]["after"]["observations"]) - set(seen["sessions"][0]["before"]["observations"])
        s["index"] = [i for i in s["index"] if i not in new]
        s["turns"][0].update(refs=[], included=[], sections=[], ranking=[])
    row, _, _ = case(c, tmp_path / "2", "B02", None, UNANSWERED, unindexed)
    assert row["stages"]["learning"][0]["lost"] == "indexed" and all(row["stages"]["learning"][0]["stages"][s] for s in integrity.SAVING)
    assert "indexing_failed" in {f["class"] for f in row["findings"]}


def test_an_empty_answer_is_only_a_loss_where_something_was_expected(c, tmp_path):
    row, _, _ = case(c, tmp_path, "B02", lambda found, r: {"observations": []})
    assert integrity.summary([row])["answers"] == {"empty and valid, although something was expected": 1}
    x = {"requested": True, "responded": True, "readable": True, "items": [], "due": False}
    assert integrity.answer_kind(x) == "empty and valid, nothing was expected" and integrity.answer_kind({**x, "responded": False}) == "no valid answer"


# ---------------------------------------------------------------- what an answer rested on

def test_an_older_note_is_never_counted_as_the_needed_one(c, tmp_path):
    """The contradiction of report 6: B04 said the new note was lost, and that it was used."""
    for how in ("satisfied", "missing", "incorrect"):
        row, _, _ = case(c, tmp_path / how, "B04", each(sections=["Gardening"]), lambda u: how if u["id"].startswith("B04.s2.t1.") and u["kind"] == "require" else None)
        for chain in row["stages"]["learning"]:
            assert chain["lost"] == "references" and chain["stages"]["used"] is None and chain["stages"]["in the request"] is None
            assert chain["usage"] in {"satisfied": (stages.OTHER, stages.LUCKY), "missing": (stages.SILENT,), "incorrect": (stages.RELATED, stages.STALE, stages.GUESS)}[how]


def test_no_combination_of_stages_contradicts_itself(c, tmp_path):
    for cid in ("B02", "B03", "B04", "X01", "L05"):
        for n, change in enumerate((None, lambda found, r: {"observations": []}, each(sections=["Gardening"]))):
            row, _, _ = case(c, tmp_path / f"{cid}{n}", cid, change)
            for chain in row["stages"]["learning"]:
                st = chain["stages"]
                assert st["received"] is None                               # no provider confirms what a model has read
                assert not (st["used"] and st["in the request"] is not True)
                if chain["lost"] and chain["lost"] != "correct":
                    assert not any(st[s] is not None for s in stages.LEARNING[stages.LEARNING.index(chain["lost"]) + 1:-1])
                assert (chain["usage"] == stages.USED) <= (st["in the request"] is True)


# ---------------------------------------------------------------- the whole way of one statement

@pytest.fixture
def free(c):
    """`lifecycle` sets the clock itself."""
    from app import clock as app_clock
    held, app_clock._source = app_clock._source, None
    yield
    app_clock._source = held


def follow(cid, change):
    calls = copy.deepcopy(lifecycle.recorded()[cid])
    for x in calls:
        if x["purpose"] == "observations":
            x["output"]["observations"] = change(x["output"]["observations"])
    return lifecycle.run(cid, calls)


@pytest.mark.parametrize("cid", ["B02", "B03", "B04"])
def test_what_report_6_lost_is_kept_used_and_can_be_undone(free, cid):
    found = lifecycle.run(cid)
    assert list(found) == list(lifecycle.STEPS) and {k: why for k, (fine, why) in found.items() if not fine} == {}


@pytest.mark.parametrize("sections", [["relationship"], [" Relationship "], ["C1"], ["C1", "Relationship"]])
def test_any_clear_way_to_name_the_section_works_to_the_end(free, sections):
    found = follow("B02", lambda rows: [{**o, "sections": sections} for o in rows])
    assert {k: why for k, (fine, why) in found.items() if not fine} == {}


def test_a_note_in_two_sections_and_one_that_repeats_it(free):
    both = follow("B02", lambda rows: [{**o, "sections": ["Relationship", "Friends"]} for o in rows])
    assert all(fine for fine, _ in both.values())
    twice = follow("B02", lambda rows: [*rows, copy.deepcopy(rows[0])])
    assert twice["committed"] == both["committed"] and twice["repeat changes nothing"][0] and twice["undone"][0]


def test_an_unknown_section_is_never_saved_somewhere_else(free):
    found = follow("B02", lambda rows: [{**o, "sections": ["Relations at work"]} for o in rows])
    assert not found["references"][0] and not found["committed"][0] and found["committed"][1] == "0 entries" and not found["in the request"][0]


# ---------------------------------------------------------------- what the notes were worth

def message(at, person, need, got, notes, right, breadth="direct"):
    return {"at": at, "person": person, "need": need, "got": got, "right": right, "breadth": breadth, "notes": [{"key": k, "class": x, "tokens": t} for k, x, t in notes]}


def test_the_figures_of_the_notes_add_up():
    rows = [message("a", "P01", ["n1"], ["n1"], [("n1", "required", 30), ("n2", "useful", 20), ("n3", "unclassified", 50)], True),
            message("b", "P02", ["n4", "n5", "n6"], ["n4"], [("n4", "required", 40), ("n7", "irrelevant", 60)], False, "broad"),
            message("c", "P02", [], [], [], None, "")]
    s = efficiency.summary([{"evidence": rows}])
    m = s["micro"]
    assert m["precision"] == [2, 5] and m["recall"] == [2, 4] and m["useful"] == [3, 4]              # an unclassified note is not called useless
    assert m["f1"] == 2 * efficiency.Fraction(2, 5) * efficiency.Fraction(1, 2) / (efficiency.Fraction(2, 5) + efficiency.Fraction(1, 2))
    assert m["all_tokens"] == 200 == sum(m["tokens"].values()) and m["useful_tokens"] == [90, 200] and (m["unneeded_tokens"], m["open_tokens"]) == (60, 50)
    assert m["unneeded"] == [1, 5] and m["open"] == [1, 5]                                           # and never counted as waste
    assert s["macro"]["recall"] == (1 + efficiency.Fraction(1, 3)) / 2 and s["sizes"] == [100, 100, 0]
    assert s["right"] == 1 and s["answered"] == 2 and s["tokens_per_right"] == 200                   # the unjudged message counts for neither
    assert s["breadth"]["direct"]["notes"] == 3 and s["breadth"]["broad"]["recall"] == [1, 3]
    assert efficiency.summary([])["micro"]["f1"] is None


def test_every_note_gets_one_class(c, tmp_path):
    for cid in ("B02", "A05", "F01c"):
        row, r, seen = case(c, tmp_path, cid)
        for t, x in zip(row["evidence"], [t for s in seen["sessions"] for t in s["turns"]]):
            assert len(t["notes"]) == sum(n["sent"] for n in x["ranking"]) and {n["class"] for n in t["notes"]} <= set(efficiency.CLASSES)
            assert set(t["got"]) <= set(t["need"]) and not [n for n in t["notes"] if n["class"] == "prohibited"]


def test_two_states_of_the_app_side_by_side(free):
    c = corpus_v2.load()
    found = {v: {i: compare.follow(c, i, lifecycle.recorded()[i], v) for i in ("B02", "A02")} for v in ("V2", "+ references", "V2.1")}
    f = {v: compare.figures(list(rows.values())) for v, rows in found.items()}
    assert f["V2"]["saved"][0] < f["+ references"]["saved"][0] == f["V2.1"]["saved"][0] == f["V2.1"]["saved"][1]
    assert f["V2"]["needed"][0] < f["V2.1"]["needed"][0] == f["V2.1"]["needed"][1] and f["V2.1"]["tokens"] < f["+ references"]["tokens"]
    text = compare.report(found)
    assert "not measured live" in text and "no score" in text and "B02.s2.t1" in text


def test_the_recording_holds_synthetic_words_only():
    c, text = corpus_v2.load(), json.dumps(lifecycle.recorded(), ensure_ascii=False)
    assert set(lifecycle.recorded()) <= set(c.cases) and "@" not in text and "Users\\" not in text


def test_a_topic_that_goes_on_never_shares_check_ins_again(c, tmp_path):
    """Sharing check-ins is allowed for one message. A follow-up stays with its topic and still sends none of them."""
    from app.domain import Feeling
    from evaluation_fakes import SETUP, Ideal
    from evaluations.personal_model import harness
    case, person = c.cases["M14"], c.personas[c.cases["M14"]["persona"]]
    d = harness.Driver(str(tmp_path / "data"), harness.Wire("M14", Ideal(case, c.oracle["M14"], person, before=lambda purpose, r: {"tags": []} if purpose == "tagging" else None).clients()), SETUP)
    ctl = d.open()
    try:
        ids = harness.seed(ctl, person)
        ctl.new_session("saved")
        ctl.set_settings(feeling=Feeling.READY)
        ctl.set_pref("mental_record", "1")
        ctl.set_pref("mental_share", "1")
        for k in case["contexts"]:
            ctl.select_context(ids[k])
        first = d.say(case["sessions"][0]["turns"][0], share=True)
        assert any(r.startswith("mental:") for r in first["refs"])
        for message in ("And what else?", "Why is that?"):
            later = d.say(message, share=False)
            assert not any(r.startswith("mental:") for r in later["refs"]) and "check-in" not in later["request"].split(message)[0].lower()
    finally:
        d.close()
