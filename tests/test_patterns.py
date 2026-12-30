"""Patterns: counting, consequences, priority, change over time, the cards and what happens when a note changes. No agent, synthetic
text only. A to F are the six starts of the worked example in docs/blueprint/pattern_detective_plan.md."""
from datetime import date, timedelta

import pytest

from app import eligible, entity_repo, personal_repo, tree_repo
from app import pattern_repo as repo
from app import pattern_rules as rules
from app.contexts_repo import create_context, delete_context

TODAY = date(2026, 12, 20)
CUES = {"groups": [["expand the plan", "added features", "keep planning"], ["haven't tried the prototype", "put off starting"]], "exclude": ["server is down"]}
STARTS = (("A", "yes", "delayed", "I planned the garden sensor for a week and felt calmer, but I didn't start on the day I meant to."),
          ("B", "yes", "on time", "I planned the quiz app for days and felt calmer. I showed Mia a rough version and started on time."),
          ("C", "yes", "delayed", "I planned the photo site a lot. I started late because I lost access to the test server."),
          ("D", "yes", "", "I planned the bike log for days and felt calmer."),
          ("E", "no", "on time", "I tried a five-minute start on the recipe box and began that day."),
          ("F", "no", "on time", "The booking page had a fixed deadline and I began that day."))


def add(conn, contexts, text, day, session=None):
    with conn:
        return personal_repo.insert_observation(conn, contexts, text, day, "user_statement", commit_id=session, source_key=text[:20] if session else None)


@pytest.fixture
def world(conn):
    ids = {n: create_context(conn, n) for n in ("Projects", "Friends", "Secret")}
    with conn:
        for i in ids.values():
            conn.execute("INSERT INTO context_nodes(context_id, use) VALUES(?, 'auto')", (i,))
    notes = {k: add(conn, [ids["Projects"]], text, f"2026-{7 + n:02d}-10" if n < 5 else "2026-12-01", f"session-{n}") for n, (k, _, _, text) in enumerate(STARTS)}
    return ids, notes


def planning(conn, ids, notes, **more):
    cases = []
    for key, occurred, start, text in STARTS:
        impacts = [repo.impact("activation", "harmful" if start == "delayed" else "helpful", 2, start, "later", [notes[key]])] if start else []
        if "calmer" in text:
            impacts.append(repo.impact("wellbeing", "helpful", 2, "calmer", "immediate", [notes[key]]))
        cases.append(repo.case(repo_event(conn, notes[key]), [notes[key]], occurred, impacts, label=key))
    return repo.blank("Planning before starting", "In personal projects, planning for long before trying anything calms the user and can delay the start",
                      contexts=[ids["Projects"]], cases=cases, cues=CUES, unit="one start of an unfamiliar project", **more)


def repo_event(conn, oid):
    return entity_repo.event_of(conn, oid)


def saved(conn, world, **more):
    with conn:
        pid = repo.create(conn, planning(conn, *world, **more), "supported", "agree", importance=4)
    return pid


def look(conn, message, ids, **kw):
    return repo.lookup(conn, message, [ids["Projects"]], eligible.resolve(conn, (), kw.pop("closed", ())), today=TODAY, **kw)


FITS = "I added features to the plan again and haven't tried the prototype."


def starts(found):
    return found["outcomes"][("activation", "later")]


# ---------------------------------------------------------------- PD-1: counting

def test_an_occasion_counts_once_however_often_it_is_told_or_filed(conn, world):
    ids, notes = world
    pid = saved(conn, world)
    again = add(conn, [ids["Projects"]], "Did I say that planning the garden sensor calmed me?", "2026-07-10", "later")
    with conn:
        entity_repo.join_event(conn, again, notes["A"])
    personal_repo.correct_observation(conn, notes["B"], context_ids=[ids["Projects"], ids["Friends"]])
    spec = repo.load(conn, pid)
    next(c for c in spec["cases"] if c["label"] == "A")["evidence"].append({"id": again, "role": "support"})
    with conn:
        repo.revise(conn, pid, spec, "told again")
    found = rules.counts(repo.load(conn, pid))
    assert (found["opportunities"], found["occurred"], found["not_occurred"]) == (6, 4, 2)
    assert starts(found)["missing"] == 1 and starts(found)["labels"] == {"delayed": 2, "on time": 1}
    calm = found["outcomes"][("wellbeing", "immediate")]
    assert (calm["helpful"], calm["missing"]) == (3, 1) and rules.describe(found) == "mixed"
    assert rules.enough(found)


def test_a_consequence_needs_a_note_and_a_case_is_there_once(conn, world):
    ids, notes = world
    spec = planning(conn, *world)
    spec["cases"][0]["impacts"].append(repo.impact("sleep_energy", "harmful", 3, "slept badly", sources=[]))
    with pytest.raises(ValueError), conn:
        repo.create(conn, spec)
    spec = planning(conn, *world)
    spec["cases"].append(dict(spec["cases"][0]))
    with pytest.raises(Exception), conn:
        repo.create(conn, spec)
    assert repo.listed(conn) == []


def test_correcting_c_reopens_it_and_withdraws_the_card_at_once(conn, world):
    ids, notes = world
    pid = saved(conn, world)
    with conn:
        repo.publish(conn, pid, today=TODAY)
    assert [c.pattern_id for c in look(conn, FITS, ids)] == [pid]
    personal_repo.correct_observation(conn, notes["C"], "I planned the photo site a lot and started on time after all.")
    assert repo.card(conn, pid) is None and look(conn, FITS, ids) == []
    assert conn.execute("SELECT COUNT(*) FROM pattern_cards WHERE text != ''").fetchone()[0] == 0
    found = rules.counts(repo.load(conn, pid))
    assert (found["occurred"], found["unknown"], found["unresolved"]) == (3, 1, 1)
    key = repo_event(conn, notes["C"])
    with conn:
        repo.revise(conn, pid, repo.rechecked(repo.load(conn, pid), key, impacts=[repo.impact("activation", "helpful", 1, "on time", sources=[notes["C"]])]))
    assert starts(rules.counts(repo.load(conn, pid)))["labels"] == {"on time": 2, "delayed": 1} and starts(rules.counts(repo.load(conn, pid)))["missing"] == 1
    assert starts(rules.counts(repo.load(conn, pid, 1)))["labels"] == {"delayed": 1, "on time": 1}      # the old revision doesn't count the changed note either


def test_a_deleted_note_takes_its_case_and_its_wording_with_it(conn, world):
    ids, notes = world
    pid = saved(conn, world)
    spec = repo.load(conn, pid)
    spec["components"] = [{"kind": "circumstance", "text": "Lost access to the test server", "status": "confirmed", "sources": [notes["C"], notes["A"]]}]
    with conn:
        repo.revise(conn, pid, spec)
        repo.publish(conn, pid, today=TODAY)
    personal_repo.delete_observation(conn, notes["C"])
    spec = repo.load(conn, pid)
    assert len(spec["cases"]) == 5 and spec["components"][0]["text"] == repo.GONE and repo.get(conn, pid)["lifecycle"] == "investigating"
    assert repo.load(conn, pid, 1) is None
    dump = "\n".join(conn.iterdump())
    assert "test server" not in dump
    for k in "ABDEF":
        personal_repo.delete_observation(conn, notes[k])
    assert repo.listed(conn) == [] and conn.execute("PRAGMA foreign_key_check").fetchall() == []


# ---------------------------------------------------------------- PD-2: consequences, priority and change

def test_benefit_cost_and_a_rare_major_cost_stay_visible(conn, world):
    spec = planning(conn, *world)
    spec["cases"][0]["impacts"][0]["magnitude"] = 4
    spec["cases"][2]["impacts"][0]["magnitude"] = 1
    with conn:
        pid = repo.create(conn, spec, "active", "agree", importance=4, wants="both")
    found = rules.counts(repo.load(conn, pid))
    cost, = rules.effects(found, "harmful")
    assert (cost["typical"], cost["major"], cost["sizes"], cost["missing"]) == (2.5, True, [1, 4], 1)
    assert {e["dimension"] for e in rules.effects(found, "helpful")} == {"activation", "wellbeing"}
    where = rules.queues(repo.load(conn, pid), repo.get(conn, pid), TODAY)
    assert {"investigate", "change", "reinforce"} == set(where) and "major" in where["investigate"]


def test_the_score_of_the_plan_and_what_withholds_it():
    names = list(rules.WEIGHTS)
    assert rules.score(dict(zip(names, (3, 4, 4, 3, 4, 2))))["score"] == 85
    assert rules.score(dict(zip(names, (1, 4, 4, 1, 2, 2))))["score"] == 60
    assert rules.score(dict(zip(names, (None, 4, 4, 3, 4, 2))))["score"] is None
    thin = rules.score({**dict.fromkeys(names), "magnitude": 3, "importance": 4})
    assert thin["score"] is None and thin["weight"] == 55 and "goal" in thin["missing"]


def series(conn, ids, pattern, step=20, last=TODAY):
    cases = []
    for n, (occurred, size) in enumerate(pattern):
        day = (last - timedelta(days=step * (len(pattern) - n))).isoformat()
        oid = add(conn, [ids["Projects"]], f"Evening {n}: I looked at the walk list.", day, f"walk-{last}-{n}")
        cases.append(repo.case(repo_event(conn, oid), [oid], occurred, [repo.impact("wellbeing", "helpful", size, "rested", sources=[oid])] if size else []))
    return repo.blank("Evening walks", "Walking after dinner helps the user rest", "strategy", [ids["Projects"]], cases=cases)


def test_a_helpful_habit_that_fades_is_noticed_and_a_break_is_not(conn, world):
    ids, _ = world
    with conn:
        pid = repo.create(conn, series(conn, ids, [("yes", 3)] * 5 + [("yes", 3)] + [("no", None)] * 4), "active", "agree")
    t = rules.trend(repo.load(conn, pid))
    assert t["behavior"] == "less" and t["rates"] == [5, 1] and not t["faded"]
    assert rules.suggestion(repo.load(conn, pid), repo.get(conn, pid)) == "changing"
    later = TODAY + timedelta(days=200)                     # nothing was told since: that is no change, only unknown
    assert rules.trend(repo.load(conn, pid)) == t and rules.standing(repo.load(conn, pid), 90, later) == "unknown"
    with conn:
        short = rules.trend(repo.load(conn, repo.create(conn, {**series(conn, ids, [("yes", 3)] * 4, last=TODAY - timedelta(days=400)), "title": "Older"})))
    assert short["behavior"] == "" and short["known"] == 4


def test_two_windows_without_it_suggest_dormancy_and_only_the_user_decides(conn, world):
    ids, _ = world
    with conn:
        pid = repo.create(conn, series(conn, ids, [("yes", 2)] + [("no", None)] * 10), "active", "agree")
        found, = repo.audit(conn, repo.listed(conn), TODAY)
    assert found["suggest"] == "dormant" and repo.get(conn, pid)["lifecycle"] == "active"


def test_an_earlier_snapshot_stays_when_the_numbers_change(conn, world):
    ids, notes = world
    pid = saved(conn, world)
    with conn:
        first = repo.snapshot(conn, pid, TODAY)
        assert repo.snapshot(conn, pid, TODAY) == first
    personal_repo.correct_observation(conn, notes["C"], "Another thing.")
    with conn:
        repo.snapshot(conn, pid, TODAY)
    assert [s["data"]["occurred"] for s in repo.snapshots(conn, pid)] == [4, 3]


# ---------------------------------------------------------------- PD-3: cards

@pytest.mark.parametrize("message, there", [
    (FITS, True), ("I added features to the plan and haven't tried the prototype. The server is down.", False), ("The test server is down.", False),
    ("What did I agree to demo on Friday?", False), ("I didn't add any features to the plan, and I tried the prototype.", False),
    ("My sister added features to the plan and hasn't tried the prototype.", False), ("If I added features to the plan I would put off starting.", False),
    ('He wrote: "I added features and haven\'t tried the prototype."', False), ("I added features to the plan.", False),
    ("What about my pattern of planning before starting?", True)])
def test_a_card_comes_only_with_a_message_that_fits(conn, world, message, there):
    pid = saved(conn, world)
    with conn:
        repo.publish(conn, pid, today=TODAY)
    assert bool(look(conn, message, world[0])) is there


def test_the_card_says_what_is_unknown_and_is_never_cut(conn, world):
    pid = saved(conn, world, aim="keep the calming part and find out when to try a prototype")
    text = rules.card_text(repo.load(conn, pid))
    assert "happened on 4 and not on 2" in text and "delayed on 2, on time on 1, unknown for 1" in text and "calmer on 3" in text and "find out when" in text
    spec = repo.load(conn, pid)
    spec["claim"] = "word " * 79
    spec["aim"] = "again " * 33
    with pytest.raises(ValueError, match="too long"):
        rules.card_text(spec)
    assert rules.fits_facts("Planning delayed the user 9 times.", repo.load(conn, pid)) and not rules.fits_facts("It calmed the user on 3 of 4.", repo.load(conn, pid))


def test_a_closed_section_vetoes_a_card_before_anything_is_ranked(conn, world):
    ids, notes = world
    pid = saved(conn, world)
    personal_repo.correct_observation(conn, notes["B"], context_ids=[ids["Projects"], ids["Secret"]])
    spec = repo.load(conn, pid)
    with conn:
        other = repo.create(conn, {**spec, "title": "Something else", "claim": "Planning calms the user", "cases": [c for c in spec["cases"] if c["label"] != "B"]}, "active", "agree")
        repo.publish(conn, pid, today=TODAY)
        repo.publish(conn, other, today=TODAY)
    assert look(conn, FITS, ids)[0].pattern_id == pid                                       # it matters more to the user
    assert [c.pattern_id for c in look(conn, FITS, ids, closed=[ids["Secret"]])] == [other]
    tree_repo.place(conn, ids["Secret"], None, use="excluded")                              # closed for good: withdrawn in the same step
    assert repo.card(conn, pid) is None and repo.card(conn, other)


def test_a_hidden_successor_keeps_the_card_out(conn, world):
    ids, notes = world
    pid = saved(conn, world)
    newer = add(conn, [ids["Secret"]], "Since then I plan less.", "2026-12-05")
    with conn:
        personal_repo.supersede(conn, notes["A"], newer)
        repo.publish(conn, pid, today=TODAY)
    assert look(conn, FITS, ids) and look(conn, FITS, ids, closed=[ids["Secret"]]) == []


def test_a_card_is_not_repeated_dropped_or_kept_past_its_time(conn, world):
    ids, _ = world
    pid = saved(conn, world)
    with conn:
        repo.publish(conn, pid, today=TODAY)
    c, = look(conn, FITS, ids)
    assert c.tokens <= rules.CARD_TOKENS and c.ref.startswith(f"pattern:{pid}@1.1")
    assert look(conn, FITS, ids, delivered={c.ref}) == look(conn, FITS, ids, off={pid}) == look(conn, FITS, ids, room=c.tokens - 1) == []
    assert repo.lookup(conn, FITS, [ids["Projects"]], eligible.resolve(conn), today=TODAY + timedelta(days=120)) == []
    with conn:
        repo.set_state(conn, pid, muted=1)
    assert look(conn, FITS, ids) == []


def test_an_undone_correction_brings_back_only_the_very_same_card(conn, world):
    ids, notes = world
    pid = saved(conn, world)
    with conn:
        repo.publish(conn, pid, today=TODAY)
        version = personal_repo.amend(conn, "observation", notes["C"], {"text": "Wrong."}, "correction", 1, "k")
    assert repo.card(conn, pid) is None
    with conn:
        assert personal_repo.undo_amend(conn, "observation", notes["C"], version, "k")
        repo.audit(conn, repo.listed(conn), TODAY)
    assert repo.card(conn, pid)["generation"] == 2 and look(conn, FITS, ids)


# ---------------------------------------------------------------- PD-6: the user's decisions

def test_a_refused_claim_is_remembered_without_its_words(conn, world):
    pid = saved(conn, world)
    spec = repo.load(conn, pid)
    with conn:
        repo.publish(conn, pid, today=TODAY)
        repo.decide(conn, pid, "reject")
        assert repo.card(conn, pid) is None and repo.suppressed(conn, spec)
        repo.delete(conn, pid)
        assert repo.suppressed(conn, spec) and not repo.suppressed(conn, repo.blank("Music", "Music in the morning helps the user wake up"))
    assert "calms" not in "\n".join(conn.iterdump())
    with conn:
        assert repo.allow_again(conn) == 1 and not repo.suppressed(conn, spec)


def test_split_and_merge_keep_the_occasions_and_never_the_permission(conn, world):
    pid = saved(conn, world)
    spec = repo.load(conn, pid)
    keys = [c["key"] for c in spec["cases"]]
    with conn:
        repo.publish(conn, pid, today=TODAY)
        one, two = repo.split(conn, pid, [{"title": "One", "claim": "First part", "keys": keys[:4]}, {"title": "Two", "claim": "Second part", "keys": keys[3:]}])
    assert repo.get(conn, pid)["lifecycle"] == "retired" and repo.card(conn, pid) is None and not repo.get(conn, one)["use_chat"]
    spec = repo.load(conn, two)
    spec["cases"][0]["occurred"] = "no"
    with conn:
        repo.revise(conn, two, spec)
        assert repo.merge(conn, one, two) == [keys[3]]
    found = rules.counts(repo.load(conn, one))
    assert len(repo.load(conn, one)["cases"]) == 6 and found["opportunities"] == 5 and found["unresolved"] == 1
    assert {x["operation"] for x in repo.lineage(conn, one)} == {"split", "merge"}


def test_a_deleted_context_withdraws_and_leaves_no_broken_reference(conn, world):
    ids, notes = world
    pid = saved(conn, world)
    with conn:
        repo.publish(conn, pid, today=TODAY)
    delete_context(conn, ids["Projects"])
    personal_repo.delete_unlinked(conn)
    assert repo.listed(conn) == [] and conn.execute("PRAGMA foreign_key_check").fetchall() == []
