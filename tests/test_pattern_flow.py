"""Patterns through the controller: the review after End session, one approved text in a chat, and an investigation. Temporary storage, a fake
provider for each role, synthetic text only."""
import json

import pytest

from app import pattern_extract as px
from app import pattern_repo as repo
from app import pattern_rules as rules
from app import providers
from app.domain import Feeling
from fakes import adapters, end_session, settle, use_agents
from test_automatic import env, ids, make  # noqa: F401 - the fixture
from test_patterns import CUES, FITS, STARTS

pytestmark = pytest.mark.integration


def case(label, occurred, note, start="", side="helpful"):
    impacts = [{"dimension": "activation", "horizon": "later", "outcome": start, "direction": side, "magnitude": 2, "attribution": "reported", "sources": [note]}] if start else []
    return {"event": label, "occurred": occurred, "sources": [note], "impacts": impacts}


def starts_in(events):
    """What a careful reader makes of the starts on one page."""
    out = []
    for label, e in events.items():
        note, text = next(iter(e["notes"].items()))
        for _, occurred, start, told in STARTS:
            if told == text:
                out.append(case(label, occurred, note, start, "harmful" if start == "delayed" else "helpful"))
    return out


def candidate(cases, **kw):
    return {"title": "Planning before starting", "kind": "behavior", "claim": "Planning for long before trying anything calms the user and can delay the start",
            "unit": "one start of a project", "rule": "a project the user could begin", "cases": cases, "components": [], "cues": CUES, **kw}


def discover(request):
    cases = starts_in(request["events"])
    return {"candidates": [candidate(cases)] if any(c["occurred"] == "yes" for c in cases) else []}


def verdict(kind="holds", **kw):
    return lambda request: {"claims": [{"claim": x, "verdict": kind, "narrower": "", "reason": "", "exceptions": [], "missing": [], "alternatives": [], "question": "", **kw}
                                       for x in request["claims"]]}


def notes(ctl, filler=0):
    career = ids(ctl)["Career"]
    out = {k: ctl.add_observation([career], text, f"2026-{7 + n:02d}-10" if n < 5 else "2026-12-01") for n, (k, _, _, text) in enumerate(STARTS)}
    for n in range(filler):
        ctl.add_observation([career], f"I had lunch number {n} in the park.", f"2026-0{1 + n % 6}-{10 + n % 18}")
    return out


def commit(ctl):
    """A session that was ended and saved, with the review turned on. Returns (session, commit)."""
    ctl.set_pref("pattern_review", "1")
    ctl.write_journal("Today was quiet.")
    sid = end_session(ctl)
    return sid, ctl.pattern_review_open(sid)


def go(ctl):
    ctl.approve_pattern_review()
    settle(ctl)
    return ctl.pattern_run


def reviewed(ctl, helper, choice="agree"):
    helper.found.update(discovery=discover, challenge=verdict())
    sid, cid = commit(ctl)
    ctl.prepare_pattern_review(cid)
    go(ctl)
    run = go(ctl)
    for c in run.changes:
        ctl.choose_change(c.id, choice)
    ctl.publish_pattern_review()
    return sid, cid


def in_chats(ctl, helper):
    reviewed(ctl, helper)
    p, = ctl.patterns()
    ctl.set_pref("pattern_chat", "1")
    ctl.use_pattern_in_chats(p["id"])
    ctl.new_session()
    ctl.set_settings(feeling=Feeling.LOST)
    ctl.set_route("remote")
    helper.picks = ["Career"]
    return p["id"]


def prepared(ctl, text=FITS):
    ctl.prepare_remote(text)
    settle(ctl)
    if ctl.helper_prepared:
        ctl.approve_helper("session")
        settle(ctl)
    return ctl.prepared


# ---------------------------------------------------------------- the review

def test_nothing_is_offered_or_sent_until_the_user_turns_it_on(env):  # noqa: F811
    ctl, _, helper, _ = env
    notes(ctl)
    ctl.write_journal("Today was quiet.")
    sid = end_session(ctl)
    assert ctl.last_commit(sid) and ctl.pattern_review_open(sid) is None and not any(helper.asked(k) for k in px.PURPOSES)
    ctl.set_pref("pattern_review", "1")
    run = ctl.prepare_pattern_review(ctl.pattern_review_open(sid))
    assert run.state == "review" and run.batches and not any(helper.asked(k) for k in px.PURPOSES)
    ids_ = [r[0] for r in ctl.store.execute("SELECT id FROM personal_observations")]
    assert not any(i in b.text for b in run.batches for i in ids_)


def test_a_finding_is_challenged_shown_and_saved_with_its_counts(env, tmp_path):  # noqa: F811
    ctl, _, helper, _ = env
    notes(ctl)
    helper.found.update(discovery=discover, challenge=verdict(alternatives=["The server was down"]))
    sid, cid = commit(ctl)
    ctl.prepare_pattern_review(cid)
    run = go(ctl)
    assert run.state == "challenge" and "calmer\"" not in run.challenges[0].text and ctl.patterns() == []
    run = go(ctl)
    c, = run.changes
    assert c.kind == "new" and "Another explanation: The server was down" in c.notes
    with pytest.raises(ValueError):
        ctl.publish_pattern_review()
    ctl.choose_change(c.id, "agree")
    ctl.publish_pattern_review()
    p, = ctl.patterns()
    assert (p["counts"]["opportunities"], p["counts"]["occurred"]) == (6, 4) and p["verdict"] == "agree" and not p["use_chat"]
    ctl.export(str(tmp_path / "out.md"), "md")
    assert ctl.pattern_review_open(sid) is None and "Planning before starting" in (tmp_path / "out.md").read_text(encoding="utf-8")
    ctl.undo_commit(sid)
    assert ctl.patterns() == [] and ctl.store.execute("SELECT COUNT(*) FROM personal_observations WHERE status = 'confirmed'").fetchone()[0] >= 6


def test_what_the_second_reading_refutes_is_not_suggested(env):  # noqa: F811
    ctl, _, helper, _ = env
    notes(ctl)
    helper.found.update(discovery=discover, challenge=verdict("reject"))
    _, cid = commit(ctl)
    ctl.prepare_pattern_review(cid)
    go(ctl)
    run = go(ctl)
    assert run.changes == [] and run.state == "done" and run.coverage["refuted"] == 1


def test_an_interrupted_run_goes_on_and_asks_nothing_twice(tmp_path):
    ctl, main, helper, _ = make(tmp_path)
    notes(ctl, filler=24)
    seen = []

    def flaky(request):
        seen.append(request)
        return providers.ProviderError("failed") if len(seen) == 2 else discover(request)
    helper.found.update(discovery=flaky, challenge=verdict())
    _, cid = commit(ctl)
    ctl.prepare_pattern_review(cid)
    run = go(ctl)
    pages = len(run.batches)
    assert pages >= 3 and run.state == "incomplete" and run.coverage["pages_done"] == pages - 1 and run.coverage["failed"] == 1
    from app.controller import Controller
    ctl.shutdown()
    again = Controller(str(tmp_path), adapters=adapters(main, helper))
    try:
        use_agents(again)
        assert again.unfinished_pattern_runs()[0]["done"] == pages - 1
        run = again.prepare_pattern_review(cid)
        assert len(run.waiting) == 1
        run = go(again)
        assert len(seen) == pages + 1 and run.state == "challenge"
        run = go(again)
        c, = run.changes
        keys = [x["key"] for x in c.spec["cases"]]
        assert len(keys) == len(set(keys)) == 6                             # one per occasion, across the pages
    finally:
        again.shutdown()


def test_an_answer_about_a_note_that_changed_meanwhile_is_dropped(env):  # noqa: F811
    ctl, _, helper, _ = env
    at = notes(ctl)
    helper.found.update(discovery=discover, challenge=verdict())
    _, cid = commit(ctl)
    ctl.prepare_pattern_review(cid)
    ctl.approve_pattern_review()
    ctl.correct_observation(at["C"], "I planned the photo site and started on time.")
    settle(ctl)
    assert ctl.pattern_run.state == "incomplete" and ctl.pattern_run.batches[0].state == "stale" and ctl.patterns() == []


def test_a_change_before_saving_leaves_that_one_out(env):  # noqa: F811
    ctl, _, helper, _ = env
    at = notes(ctl)
    helper.found.update(discovery=discover, challenge=verdict())
    _, cid = commit(ctl)
    ctl.prepare_pattern_review(cid)
    go(ctl)
    run = go(ctl)
    ctl.choose_change(run.changes[0].id, "agree")
    ctl.correct_observation(at["A"], "Something else.")
    assert ctl.publish_pattern_review().skipped == ["Planning before starting"] and ctl.patterns() == []


def test_undo_during_a_run_lets_nothing_be_written(env):  # noqa: F811
    ctl, _, helper, _ = env
    notes(ctl)
    helper.found.update(discovery=discover)
    sid, cid = commit(ctl)
    ctl.prepare_pattern_review(cid)
    ctl.approve_pattern_review()
    ctl.undo_commit(sid)
    settle(ctl)
    assert ctl.pattern_run is None and ctl.patterns() == []
    assert ctl.store.execute("SELECT COUNT(*) FROM pattern_run_batches WHERE result_json != ''").fetchone()[0] == 0


def test_undo_keeps_a_pattern_the_user_edited_since(env):  # noqa: F811
    ctl, _, helper, _ = env
    notes(ctl)
    sid, _ = reviewed(ctl, helper)
    p, = ctl.patterns()
    ctl.change_pattern(p["id"], p["current_rev"], title="My planning")
    assert "the pattern “Planning before starting”" in ctl.undo_commit(sid)["kept"]
    assert [x["title"] for x in ctl.patterns()] == ["My planning"]


def test_a_session_only_chat_leaves_no_trace_and_a_deleted_chat_no_broken_reference(env):  # noqa: F811
    ctl, _, helper, _ = env
    notes(ctl)
    sid, _ = reviewed(ctl, helper)
    ctl.delete_session(sid)
    assert ctl.patterns()[0]["counts"]["occurred"] == 4 and ctl.store.execute("PRAGMA foreign_key_check").fetchall() == []
    ctl.new_session("session_only")
    ctl.write_journal("Only for now.")
    ctl.end_session()
    sid = ctl.current.id
    ctl.close_without_summary(sid)
    assert ctl.last_commit(sid) and ctl.pattern_review_open(sid) is None


@pytest.mark.parametrize("choice", ["accept", "leave"])
def test_two_patterns_from_unlinked_contexts_are_connected_once(env, choice):  # noqa: F811
    ctl, _, _, _ = env
    at = ids(ctl)
    both = [ctl.add_observation([at["Career"], at["Family"]], f"I worked late and called nobody, week {n}.", f"2026-1{n}-10") for n in range(3)]
    for title, claim, place in (("Late work", "Working late in the evening", "Career"), ("Silence", "Calling nobody at home", "Family")):
        ctl.add_pattern(title, claim, [at[place]], both)

    def suggested():
        ctl.new_session()
        sid, cid = commit(ctl)
        run = ctl.prepare_pattern_review(cid)
        while run.state in ("review", "challenge"):
            run = go(ctl)
        return sid, [c for c in run.changes if c.kind == "relation"]
    sid, (c,) = suggested()
    ctl.choose_change(c.id, choice)
    ctl.publish_pattern_review(leave_rest=True)
    shown = ctl.pattern(c.pattern)["relations"]
    assert [x["status"] for x in shown] == (["active"] if choice == "accept" else [])
    again, more = suggested()
    assert more == []
    ctl.undo_commit(sid)
    assert ctl.pattern(c.pattern)["relations"] == []


def test_a_refused_finding_does_not_come_back(env):  # noqa: F811
    ctl, _, helper, _ = env
    notes(ctl)
    reviewed(ctl, helper, "reject")
    assert ctl.patterns() == [] and ctl.refused_patterns() == 1
    ctl.add_observation([ids(ctl)["Career"]], "I planned the garden path.", "2026-12-10")
    ctl.new_session()
    _, cid = commit(ctl)
    ctl.prepare_pattern_review(cid)
    run = go(ctl)
    assert not [c for c in run.changes if c.kind == "new"] and run.challenges == []


def test_the_agent_is_told_what_counts_as_an_occurrence_and_how_many_are_needed():
    for purpose in ("discovery", "inventory", "challenge", "reconstruct", "conclude"):          # all that return cases
        assert "never about what came of it" in px.SYSTEMS[purpose] and "Occasions of the other way" in px.SYSTEMS[purpose]
    assert "the thing is not that result" in px.SYSTEMS["reconstruct"] and all("is no impact" in s for s in px.SYSTEMS.values())
    assert rules.NEEDED_CASES == 3 and "once it occurred on three occasions" in px.SYSTEMS["discovery"]


@pytest.mark.parametrize("late_only", [False, True])
def test_a_result_that_differs_does_not_take_an_occasion_away(late_only):
    """Four walks, of which two were followed by a late start: counted as walks they are enough, counted as late starts they are not."""
    spec = {"cases": [repo.case(f"k{n}", [f"n{n}"], "yes" if not late_only or late else "no", [repo.impact("activation", "harmful" if late else "helpful", None, "", sources=[f"n{n}"])],
                                evidence=[{"id": f"n{n}", "role": "support", "version": 1, "ok": True, "told": f"s{n}"}]) for n, late in enumerate((True, False, True, False))]}
    assert rules.enough(rules.counts(spec)) is not late_only


@pytest.mark.parametrize("change", [{"lifecycle": "retired"}, {"muted": True}])
def test_a_pattern_put_away_does_not_return_under_another_title(env, change):  # noqa: F811
    ctl, _, helper, _ = env
    notes(ctl)
    reviewed(ctl, helper)
    p, = ctl.patterns()
    ctl.set_pattern(p["id"], **change)
    ctl.add_observation([ids(ctl)["Career"]], "I planned the garden path for long and the start was delayed.", "2026-12-10")

    def again(request):
        found = discover(request)
        for x in found["candidates"]:
            x["title"] = "Planning first"
        return found
    helper.found.update(discovery=again, inventory={"patterns": []})
    ctl.new_session()
    _, cid = commit(ctl)
    ctl.prepare_pattern_review(cid)
    run = go(ctl)
    assert not [c for c in run.changes if c.kind in ("new", "update")] and len(ctl.patterns()) == 1


def test_a_new_occasion_updates_a_pattern_as_one_reviewed_revision(env):  # noqa: F811
    ctl, _, helper, _ = env
    notes(ctl)
    reviewed(ctl, helper)
    ctl.add_observation([ids(ctl)["Career"]], "I planned the garden path for long and the start was delayed.", "2026-12-10")

    def inventory(request):
        label, e = next((k, e) for k, e in request["events"].items() if "garden path" in str(e))
        return {"patterns": [{"pattern": "P1", "state": "changed", "reason": "One more start.", "cases": [{**case(label, "yes", next(iter(e["notes"])), "delayed", "harmful"), "case": ""}]}]}
    helper.found.update(discovery={"candidates": []}, inventory=inventory)
    ctl.new_session()
    sid, cid = commit(ctl)
    ctl.prepare_pattern_review(cid)
    run = go(ctl)
    if run.state == "challenge":
        run = go(ctl)
    c = next(c for c in run.changes if c.kind == "update")
    for x in run.changes:
        ctl.choose_change(x.id, "accept" if x is c else "leave")
    ctl.publish_pattern_review()
    p, = ctl.patterns()
    assert (p["current_rev"], p["counts"]["opportunities"], p["counts"]["occurred"]) == (2, 7, 5)
    ctl.undo_commit(sid)
    p, = ctl.patterns()
    assert (p["current_rev"], p["counts"]["opportunities"]) == (1, 6)


def test_invented_labels_foreign_feelings_and_doubles_are_dropped():
    e = {"key": "k1", "date": "2026-07-01", "contexts": {"c"}, "notes": [{"id": "n1", "version": 1, "text": "Mia was sad.", "date": "", "told": "s"}]}
    _, labels = px.discovery_request([e], {}, [])
    sad = {"dimension": "wellbeing", "horizon": "later", "outcome": "sad", "direction": "harmful", "magnitude": 3, "attribution": "reported", "sources": ["N1"]}
    rows = [{"event": "E1", "occurred": "yes", "sources": ["N1"], "impacts": [sad]}, {"event": "E1", "occurred": "no", "sources": ["N1"], "impacts": []},
            {"event": "E9", "occurred": "yes", "sources": ["N9"], "impacts": []}]
    (spec,), dropped = px.read_candidates({"candidates": [candidate(rows)]}, labels)
    assert [(c["key"], c["occurred"], c["impacts"]) for c in spec["cases"]] == [("k1", "yes", [])]
    assert sorted(dropped) == ["duplicate_case", "not_the_user", "unknown_label"]


@pytest.mark.parametrize("extra_sources, recovered", [
    ([], True), (["N2"], True), (["N3"], False), (["N99"], False),
])
def test_event_description_can_only_be_recovered_from_one_cited_occasion(extra_sources, recovered):
    events = [
        {"key": key, "date": "", "contexts": {"c"}, "notes": [
            {"id": note, "version": 1, "text": "I felt calmer after walking.", "date": "", "told": "s"}
            for note in notes_at_event]}
        for key, notes_at_event in [("first", ["n1", "n2"]), ("second", ["n3"])]
    ]
    _, labels = px.discovery_request(events, {}, [])
    row = case("Walk by the river, then studying", "yes", "N1", "felt calmer")
    row["impacts"][0]["sources"].extend(extra_sources)
    found, dropped = px.read_candidates({"candidates": [candidate([row])]}, labels)
    if recovered:
        assert not dropped
        assert [c["key"] for c in found[0]["cases"]] == ["first"]
        assert found[0]["cases"][0]["impacts"][0]["outcome"] == "felt calmer"
    else:
        assert found == []
        assert "unknown_label" in dropped


def test_event_schema_only_offers_labels_from_this_request():
    event = {"key": "first", "date": "", "contexts": {"c"}, "notes": []}
    _, labels = px.discovery_request([event], {}, [])
    schema = px.answer_schema("discovery", labels)
    case_schema = schema["properties"]["candidates"]["items"]["properties"]["cases"]["items"]
    assert case_schema["properties"]["event"]["enum"] == ["E1"]
    assert px.CASE["properties"]["event"] == {"type": "string"}


def test_review_marks_unusable_occasions_as_partial_coverage(env):  # noqa: F811
    ctl, _, helper, _ = env
    notes(ctl)
    helper.found["discovery"] = {"candidates": [candidate([case("Unresolved event", "yes", "N99")])]}
    _, cid = commit(ctl)
    ctl.prepare_pattern_review(cid)
    run = go(ctl)
    assert not run.changes
    assert run.coverage["partial"] == 1


# ---------------------------------------------------------------- in a chat

def test_one_approved_text_goes_with_a_fitting_message_and_costs_no_call(env):  # noqa: F811
    ctl, main, helper, _ = env
    notes(ctl)
    pid = in_chats(ctl, helper)
    before = {k: len(helper.asked(k)) for k in px.PURPOSES}
    p = prepared(ctl)
    section = next(s for s in p.request.sections if s.key == f"pattern:{pid}")
    assert section.removable and not section.editable and section.text == repo.card(ctl.store, pid)["text"]
    ctl.approve_remote()
    settle(ctl)
    assert section.text in main.calls[-1]["prompt"] and before == {k: len(helper.asked(k)) for k in px.PURPOSES}
    p = prepared(ctl, "Again I added features to the plan and put off starting.")
    assert p is None or p.request.pattern_ids() == []                       # the agent has it already


def test_a_text_left_out_stays_out_of_the_session(env):  # noqa: F811
    ctl, main, helper, _ = env
    notes(ctl)
    pid = in_chats(ctl, helper)
    p = prepared(ctl)
    ctl.approve_remote(request=p.request.without(f"pattern:{pid}"))
    settle(ctl)
    assert "pattern:" not in main.calls[-1]["prompt"]
    p = prepared(ctl, "Again I added features to the plan and put off starting.")
    assert p is None or p.request.pattern_ids() == []
    assert "pattern:" not in main.calls[-1]["prompt"]


def test_a_change_between_preview_and_sending_takes_the_text_out(env):  # noqa: F811
    ctl, main, helper, _ = env
    at = notes(ctl)
    in_chats(ctl, helper)
    assert prepared(ctl).request.pattern_ids()
    calls = len(main.calls)
    ctl.correct_observation(at["C"], "I planned the photo site and started on time.")
    ctl.approve_remote()
    settle(ctl)
    assert len(main.calls) == calls and ctl.prepared.request.pattern_ids() == []


@pytest.mark.parametrize("off", ["pref", "session", "unrelated"])
def test_no_text_when_it_is_off_or_does_not_fit(env, off):  # noqa: F811
    ctl, _, helper, _ = env
    notes(ctl)
    in_chats(ctl, helper)
    if off == "pref":
        ctl.set_pref("pattern_chat", "0")
    if off == "session":
        ctl.set_patterns_here(False)
    assert prepared(ctl, "The test server is down." if off == "unrelated" else FITS).request.pattern_ids() == []


# ---------------------------------------------------------------- an investigation

def investigation(ctl, helper, answer=True):
    ctl.set_pref("pattern_investigate", "1")
    helper.found.update(
        scope=lambda r: {"premise": "That planning comes before late starts", "unit": "one start of a project", "rule": "a project the user could begin", "exception": "a late start without planning",
                         "sections": [k for k, s in r["sections"].items() if "Career" in s["name"]]},
        reconstruct=lambda r: {"candidates": [candidate([c for c in starts_in(r["events"])])], "alternatives": ["No fixed deadline"], "question": "What helped with the quiz app?", "unknown": ""},
        challenge=verdict("narrow", narrower="In new projects, long planning can delay the start unless somebody sees a rough version", question="What helped with the quiz app?"))
    inv = ctl.start_investigation("Why do I start so late?", [ids(ctl)["Career"]])
    ctl.approve_investigation_step()
    settle(ctl)
    assert inv.state == "evidence"
    ctl.investigate_in()
    assert inv.state == "reconstruct" and "quiz app" in inv.batch.text
    ctl.approve_investigation_step()
    settle(ctl)
    return inv


def test_an_investigation_compares_asks_and_takes_a_saved_answer(env):  # noqa: F811
    ctl, _, helper, _ = env
    at = notes(ctl)
    inv = investigation(ctl, helper)
    assert inv.state == "table" and rules.counts(inv.spec)["opportunities"] == 6
    ctl.challenge_investigation()
    assert "No fixed deadline" not in inv.batch.text
    ctl.approve_investigation_step()
    settle(ctl)
    assert inv.state == "question" and inv.asked == "What helped with the quiz app?"
    key = repo._note(ctl.store, at["C"])["event"]

    def conclude(request):
        label = next(k for k, c in request["cases"].items() if "photo site" in str(c))
        return {"claim": "Long planning can delay the start unless somebody sees a rough version", "title": "Planning before starting", "strongest": "", "exception": "", "remaining": "", "changed": "One case",
                "cases": [{**case("", "yes", request["answer_note"], "on time"), "case": label}]}
    helper.found["conclude"] = conclude
    ctl.answer_investigation("I was wrong: I started the photo site on time.", ids(ctl)["Career"], key)
    ctl.approve_investigation_step()
    settle(ctl)
    assert inv.state == "decide"
    pid = ctl.decide_investigation("agree")
    p = ctl.pattern(pid)
    assert p["counts"]["outcomes"][("activation", "later")]["labels"] == {"on time": 2, "delayed": 1} and p["counts"]["opportunities"] == 6
    assert ctl.investigation is None and p["verdict"] == "agree" and not p["use_chat"]


def test_an_unsaved_answer_changes_no_occasion_and_discarding_leaves_nothing(env):  # noqa: F811
    ctl, _, helper, _ = env
    notes(ctl)
    inv = investigation(ctl, helper)
    ctl.challenge_investigation()
    ctl.approve_investigation_step()
    settle(ctl)
    helper.found["conclude"] = lambda r: {"claim": "Planning can delay the start", "title": "", "strongest": "", "exception": "", "remaining": "", "changed": "",
                                          "cases": [{**case("", "no", "N1"), "case": "K1"}]}
    before = rules.counts(inv.spec)["occurred"]
    ctl.answer_investigation("Showing it to Mia helped.")
    ctl.approve_investigation_step()
    settle(ctl)
    assert rules.counts(inv.spec)["occurred"] == before
    ctl.decide_investigation("discard")
    assert ctl.patterns() == [] and ctl.investigation is None


def test_too_little_to_compare_ends_without_a_finding(env):  # noqa: F811
    ctl, _, helper, _ = env
    career = ids(ctl)["Career"]
    for n in range(4):
        ctl.add_observation([career], STARTS[0][3] + f" Round {n}.", f"2026-0{n + 1}-10")
    ctl.set_pref("pattern_investigate", "1")
    helper.found.update(scope=lambda r: {**{k: "x" for k in ("premise", "unit", "rule", "exception")}, "sections": list(r["sections"])},
                        reconstruct=lambda r: {"candidates": [candidate([case(k, "yes", next(iter(e["notes"])), "delayed", "harmful") for k, e in r["events"].items()])], "alternatives": [],
                                               "question": "", "unknown": ""})
    inv = ctl.start_investigation("Why do I start so late?", [career])
    ctl.approve_investigation_step()
    settle(ctl)
    ctl.investigate_in()
    ctl.approve_investigation_step()
    settle(ctl)
    assert inv.state == "too_little" and "makes the difference" in inv.unknown
    with pytest.raises(ValueError):
        ctl.decide_investigation("agree")
