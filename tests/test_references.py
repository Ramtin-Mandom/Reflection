"""What a model's reference may stand for (app/references.py), what is counted when it can't be followed (app/validation.py) and
the answer formats that list only what was offered. Synthetic text only."""
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import recall, references, validation as v
from app import session_extract as ex

GARDEN, CHOIR, CAFE = {"id": "s1", "name": "Garden"}, {"id": "s2", "name": "Choir"}, {"id": "s3", "name": "Café  Nord"}
GOALS = [{"goal": {"id": "g", "text": "Sing a solo"}, "milestones": [{"id": "m1", "title": "Learn it", "status": "open"},
                                                                    {"id": "m2", "title": "Choose it", "status": "met"}]}]
TEXT = "I planted the beans today."


def frozen(*contexts, others=(), text=TEXT):
    turn = {"id": "t1", "seq": 1, "role": "user", "text": text, "created_utc": "2026-05-20T12:00:00+00:00"}
    reply = {**turn, "id": "t2", "seq": 2, "role": "assistant", "text": "You did well with the beans."}
    return ex.freeze([turn, reply], contexts or (GARDEN, CHOIR, CAFE), GOALS, others)


def read(sections, f=None, **kw):
    f = f or frozen()
    item = {"source": "T1", "quote": TEXT[:-1], "text": TEXT, "title": "", "category": "life_event", "sections": sections, "time": "now",
            "date": "", "origin": "reported", **kw}
    return ex.parse_observations({"observations": [item]}, f)


@pytest.mark.parametrize("given, ids, normalized", [
    (["C1"], ["s1"], 0), (["c1"], ["s1"], 1), (["  C2 "], ["s2"], 1), (["Garden"], ["s1"], 1), (["gARDEN "], ["s1"], 1),
    (["CAFE\u0301 nord"], ["s3"], 1), (["Choir", "C1"], ["s2", "s1"], 1), (["C1", "Garden", "c1"], ["s1"], 2),
    (["C1", "C2", "C3"], ["s1", "s2", "s3"], 0), ("Garden", ["s1"], 1)])
def test_a_section_may_be_meant_by_its_label_or_by_its_one_name(given, ids, normalized):
    found, checks = read(given)
    assert found[0]["context_ids"] == ids and "unresolved" not in found[0]
    assert (checks.received, checks.accepted, checks.rejected, checks.normalized_references) == (1, 1, 0, normalized)


@pytest.mark.parametrize("given, code", [
    (["C9"], v.UNKNOWN_SECTION), (["Gardn"], v.UNKNOWN_SECTION), (["Garden shed"], v.UNKNOWN_SECTION), (["Diary"], v.UNAUTHORIZED_SECTION),
    ([" diary"], v.UNAUTHORIZED_SECTION), (["G1"], v.UNKNOWN_SECTION), (["Sing a solo"], v.UNKNOWN_SECTION), (["M1"], v.UNKNOWN_SECTION),
    ([], v.NO_SECTION), (None, v.NO_SECTION), ([None, 3, ""], v.UNKNOWN_SECTION), ([{"id": "C1"}], v.UNKNOWN_SECTION)])
def test_anything_else_is_refused_with_its_reason(given, code):
    found, checks = read(given, frozen(others=["Diary"]))
    assert found == [] and dict(checks.reasons) == {code: 1} and checks.nothing_left


def test_two_sections_that_a_name_fits_are_ambiguous_unless_it_is_exact():
    f = frozen({"id": "a", "name": "Work"}, {"id": "b", "name": "work"})
    assert read(["Work"], f)[0][0]["context_ids"] == ["a"] and read(["work"], f)[0][0]["context_ids"] == ["b"]
    assert dict(read(["WORK"], f)[1].reasons) == {v.AMBIGUOUS_SECTION: 1}
    twins = frozen({"id": "a", "name": "Work"}, {"id": "b", "name": "Work"})
    assert dict(read(["Work"], twins)[1].reasons) == {v.AMBIGUOUS_SECTION: 1} and read(["C2"], twins)[0][0]["context_ids"] == ["b"]


def test_a_section_that_is_called_like_a_label_can_not_be_confused_with_one():
    f = frozen({"id": "a", "name": "C2"}, {"id": "b", "name": "Garden"}, {"id": "c", "name": "g1"})
    assert [k for k, x in f.labels.items() if x["type"] == "context"] == ["C1", "C3", "C4"] and "G1" not in f.labels
    assert read(["C2"], f)[0][0]["context_ids"] == ["a"]
    clash = {"C1": {"type": "context", "id": "a", "name": "C2"}, "C2": {"type": "context", "id": "b", "name": "Garden"}}
    assert references.resolve("C2", clash, "context", names=True) == (None, v.AMBIGUOUS_SECTION)


def test_a_partly_known_list_keeps_what_is_known_and_says_so():
    found, checks = read(["C1", "Kitchen", "Diary"], frozen(others=["Diary"]))
    assert found[0]["context_ids"] == ["s1"] and found[0]["unresolved"] == 2
    assert checks.to_json() == {"received": 1, "accepted": 1, "rejected": 0, "partially_resolved": 1, "normalized_references": 0, "rejection_reasons": {},
                                "unresolved_references": {v.UNKNOWN_SECTION: 1, v.UNAUTHORIZED_SECTION: 1}}
    assert v.notes({"observations": checks.to_json()}) == ["1 observation was saved, but not in every section it was meant for."]


@pytest.mark.parametrize("change, code", [
    ({"quote": ""}, v.MISSING_EVIDENCE), ({"quote": "I planted the roses"}, v.QUOTE_NOT_FOUND), ({"source": "T7"}, v.INVALID_SOURCE),
    ({"source": "Garden"}, v.INVALID_SOURCE), ({"source": "T2", "quote": "You did well"}, v.UNSUPPORTED_SPEAKER), ({"text": " "}, v.MISSING_FIELD),
    ({"category": "gossip"}, v.INVALID_CATEGORY), ({"text": "I want to kill myself."}, v.SENSITIVE)])
def test_every_other_check_still_counts_for_a_section_called_by_its_name(change, code):
    found, checks = read(["Garden"], **change)
    assert found == [] and dict(checks.reasons) == {code: 1} and checks.nothing_left == (code not in v.EXPECTED)


def test_repeats_too_many_and_parts_that_are_none():
    f = frozen()
    item = {"source": "T1", "quote": TEXT[:-1], "text": TEXT, "title": "", "category": "life_event", "sections": ["C1"], "time": "now", "date": "",
            "origin": "reported"}
    rows = [item, dict(item), "x", *({**item, "text": f"I planted bean number {n}."} for n in range(ex.MAX_OBSERVATIONS))]
    _, checks = ex.parse_observations({"observations": rows}, f)
    assert dict(checks.reasons) == {v.DUPLICATE: 1, v.INVALID_STRUCTURE: 1, v.LIMIT: 1} and checks.received == checks.accepted + checks.rejected == len(rows)


def test_goals_and_milestones_need_their_labels():
    out = ex.parse_summary({"summary": "x", "goals": [{"goal": "Sing a solo", "note": "n", "met": ["M1"]}, {"goal": " g1", "note": "I sang.", "met": [
        "Learn it", "M2", "m1"]}]}, frozen())
    assert [(g["goal_id"], g["met"]) for g in out["goals"]] == [("g", ["m1"])]
    assert dict(out["checks"].reasons) == {v.UNKNOWN_REFERENCE: 1} and out["checks"].partially_resolved == 1


def test_the_helper_may_name_a_section_but_nothing_that_was_not_offered():
    _, labels = recall.tag_request("Hi", [GARDEN, CHOIR])
    names = {"s1": "Garden", "s2": "Choir"}
    assert recall.parse_tags({"tags": ["choir", "C1", "C2"]}, labels, names) == ["s2", "s1"]
    with pytest.raises(ValueError):
        recall.parse_tags({"tags": ["C1", "Diary"]}, labels, names)


# ---------------------------------------------------------------- answer formats

def enum(schema, *path):
    for k in path:
        schema = schema["items"] if k == "[]" else schema["properties"][k]
    return schema.get("enum")


def test_an_answer_format_lists_only_what_its_request_offers():
    f = frozen(GARDEN, CHOIR, others=["Diary"])
    observe = ex.observe_schema(f)
    assert enum(observe, "observations", "[]", "sections", "[]") == ["C1", "C2"] and enum(observe, "observations", "[]", "source") == ["T1"]
    assert enum(ex.summary_schema(f), "goals", "[]", "goal") == ["G1"] and enum(ex.summary_schema(f), "goals", "[]", "met", "[]") == ["M1"]
    assert not any(x in json.dumps(observe) for x in ("Diary", "Garden", "Choir"))
    text, labels = ex.compare_request([{"context_ids": ["s1"], "text": "a", "date": ""}], [{"id": "e1", "context_ids": ["s1"], "text": "b", "event_date": ""}], {"s1": "Garden"})
    assert enum(ex.compare_schema(labels), "decisions", "[]", "earlier_id") == ["", "E1"]
    _, views = ex.overview_request([{"context": GARDEN, "previous": "", "notes": [{"id": "x", "text": "a", "date": "", "status": "confirmed"}]}])
    assert enum(ex.overview_schema(views), "overviews", "[]", "sources", "[]") == ["N1"]
    assert enum(recall.tag_schema(["C1"]), "tags", "[]") == ["C1"]


def test_an_empty_or_very_long_catalog_gives_a_valid_format():
    for schema in (ex.observe_schema(), recall.tag_schema(), ex.summary_schema(ex.freeze([], [], [])), ex.compare_schema(), ex.overview_schema({})):
        assert '"enum": []' not in json.dumps(schema) and '"enum": [""]' not in json.dumps(schema)
    assert references.allowed([f"T{i}" for i in range(references.MAX_ENUM + 1)]) == {"type": "string"}


def test_formats_of_different_requests_share_nothing():
    makers = [frozen(GARDEN), frozen(GARDEN, CHOIR), frozen(GARDEN, CHOIR, CAFE)] * 20
    with ThreadPoolExecutor(6) as pool:
        made = list(pool.map(ex.observe_schema, makers))
    assert [len(enum(s, "observations", "[]", "sections", "[]")) for s in made] == [1, 2, 3] * 20
    enum(made[0], "observations", "[]", "sections", "[]").append("C9")
    made[0]["properties"]["observations"]["items"]["properties"]["text"]["enum"] = ["x"]
    assert "C9" not in json.dumps(made[3]) and ex.observe_schema(makers[0]) == made[3] and "enum" not in ex.OBSERVE_SCHEMA["properties"]["observations"][
        "items"]["properties"]["text"]


# ---------------------------------------------------------------- what is told and kept

def test_counts_and_codes_never_hold_what_was_written():
    _, checks = read(["Secret society"], frozen(others=["Secret society"]))
    told = json.dumps(checks.to_json()) + " ".join(v.notes({"observations": checks.to_json()}))
    assert "Secret" not in told and "beans" not in told and "could not be linked to a section" in told
    assert set(checks.reasons) <= set(v.CODES)
    assert v.notes({"observations": {"normalized_references": 3, "received": 2, "accepted": 2}}) == []       # a harmless correction is no news
