"""Rules that must hold before any model is asked, and faults injected on purpose. Everything runs on the real controller with
stand-in agents in temporary folders; nothing is called and nothing is scored.

    .venv/Scripts/python -m evaluations.context_remake --offline

The comparison of the five configurations with prepared answers stays a command of its own (`python -m evaluations.group_b.run`).
"""
import copy
import itertools
import json
import os
import re
import shutil
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict, replace

from app import clock, db, providers, recall, reorganize, selector, session_commit
from evaluations.context_remake import attribution, checks, corpus, driver, standins

BUDGETS = {  # what version 1 of this benchmark was written against; a change of the app has to be looked at here first
    "normal": {"branches": 2, "opening_calls": 2, "continuing_calls": 1, "contexts": 2, "neighbors": 1, "directory_tokens": 1200, "evidence_tokens": 1800, "seconds": 5.0},
    "deep": {"branches": 3, "opening_calls": 3, "continuing_calls": 2, "contexts": 4, "neighbors": 2, "directory_tokens": 2400, "evidence_tokens": 3600, "seconds": 10.0}}


def need(holds, what):
    if not holds:
        raise AssertionError(what)


# ---------------------------------------------------------------- a laboratory for one person

@contextmanager
def lab(c, cid, folder, arm=None, faults=None, change=None):
    """An open, filled case that hasn't run its script: (driver, wire, actor). `change(person)`: alters a copy of the person first."""
    case = c.cases[cid]
    person = copy.deepcopy(c.people[case["person"]])
    if change:
        change(person)
    arm = arm or case["arm"]
    actor = standins.Actor(person, case, c.keys[cid], arm, faults)
    wire = driver.Tap(cid, actor.clients())
    actor.step = lambda: wire.step
    d = driver.Case(tempfile.mkdtemp(dir=folder), wire, standins.SETUP, arm, False, person, case["mental"])
    with clock.use(driver.Time()):
        d.open()
        try:
            d.fill(case["links"])
            yield d, wire, actor
        finally:
            wire.allowed = set()
            d.close()


def run(c, cid, folder, arm=None, faults=None, change=None, client=None, case=None):
    """The whole script of a case with stand-ins: (what was seen, its checks)."""
    case = case or c.cases[cid]
    person = copy.deepcopy(c.people[case["person"]])
    if change:
        change(person)
    arm = arm or case["arm"]
    actor = standins.Actor(person, case, c.keys[cid], arm, faults)
    clients = actor.clients()
    if client:
        clients = client(clients)
    wire = driver.Tap(cid, clients)
    actor.step = lambda: wire.step
    seen = driver.run_case(case, person, os.path.join(tempfile.mkdtemp(dir=folder), "profile"), wire, standins.SETUP, arm)
    return seen, checks.Reader(person, case, c.keys[cid], seen).run()


def step(seen, sid):
    return next(s for s in seen["steps"] if s["id"] == sid)


def sent(wire, *purposes):
    """The kinds of requests that reached a client."""
    return [x["purpose"] for x in wire.calls if x["outcome"] != "refused" and (not purposes or x["purpose"] in purposes)]


@contextmanager
def ids_in_order():
    """IDs that rise in the order in which records are made. The app breaks a tie between equal matches by the ID, so with random ones
    two identical runs may show the same two sections in either order."""
    real, count = db.new_id, itertools.count(1)
    db.new_id = lambda: f"{next(count):07x}" + "0" * 25
    try:
        yield
    finally:
        db.new_id = real


def normal(seen):
    """What went out and what was chosen, without anything that differs between two identical runs."""
    ids = {v: k for k, v in seen["ids"].items()}

    def plain(text):
        for i, k in ids.items():
            text = text.replace(i, k).replace(i[:7], k)
        return re.sub(r"#[0-9a-f]{7}\b", "#new", text)           # a note the case itself has saved
    out = []
    for s in seen["steps"]:
        if s["do"] == "say":
            lines = [w for w in s["request"].split("\n") if not w.startswith("REFLECTION REQUEST")]
            menus = [json.loads(m["text"]) for m in s["trace"].get("menus", [])]
            ranking = [[ids.get(r["id"], "?"), r["sent"], r["why"], r["points"]] for r in s["trace"]["ranking"]]
            out.append([s["id"], plain("\n".join(lines)), menus, ranking, plain(json.dumps(s["trace"].get("reasons", {}))), s["reply"]])
    return out


# ---------------------------------------------------------------- the profile

def fresh_upgraded_and_reopened(c, folder):
    with lab(c, "C08a", folder) as (d, wire, _):
        ctl, before = d.ctl, d.state()
        ctl.set_up_tree()
        need(d.state()["contexts"] == before["contexts"], "setting the tree up again changed it")
        ctl.update_context(d.ids["projects"], name="My projects")
        d.reopen()
        d.ctl.set_up_tree()
        after = d.state()
        need(after["contexts"][d.ids["projects"]]["name"] == "My projects", "a renamed root lost its name")
        need(set(after["contexts"]) == set(before["contexts"]), "a renamed root was created a second time")
        need(all(after[k] == before[k] for k in ("observations", "goals", "goal_contexts", "links", "overviews", "mentions")), "reopening changed the record")
        need(not wire.calls, "something was sent")
    path = os.path.join(tempfile.mkdtemp(dir=folder), "reflection.db")
    conn = db.connect(path)
    conn.execute("INSERT INTO contexts(id, name, body, created_utc, updated_utc) VALUES('old', 'Study', 'Second year.', 'x', 'x')")
    conn.execute("INSERT INTO personal_observations(id, commit_id, source_key, text, precision, origin, status, recorded_utc, updated_utc) "
                 "VALUES('o', 'k', 'e1/T1:a', 'Synthetic.', 'unknown', 'user_entry', 'confirmed', 'x', 'x')")
    conn.execute("INSERT INTO observation_contexts(observation_id, context_id) VALUES('o', 'old')")
    conn.execute("INSERT INTO goals(id, text, status, created_utc, updated_utc) VALUES('g', 'A goal', 'active', 'x', 'x')")
    for t in reversed(db.TREE_TABLES):
        conn.execute(f"DROP TABLE {t}")
    for t, column in (("personal_observations", "unfiled"), ("personal_observations", "topic"), ("personal_revisions", "actor")):
        conn.execute(f"ALTER TABLE {t} DROP COLUMN {column}")
    conn.execute("UPDATE meta SET value = '8' WHERE key = 'schema_version'")
    conn.commit()
    conn.close()
    conn = db.connect(path)
    try:
        need(db.schema_version(conn) == db.SCHEMA_VERSION and os.path.exists(f"{path}.v8.bak"), "the previous version was not upgraded with a copy")
        need(tuple(conn.execute("SELECT observation_id, context_id FROM observation_contexts").fetchone()) == ("o", "old") and conn.execute("SELECT id FROM goals").fetchone()[0] == "g", "the upgrade lost an ID")
        need(conn.execute("SELECT COUNT(*) FROM context_nodes").fetchone()[0] == 0, "an old section was placed without asking")
    finally:
        conn.close()


def order_and_reopening_change_nothing(c, folder):
    def once(cid):
        with ids_in_order():
            return normal(run(c, cid, folder)[0])
    first, again = [once(i) for i in ("C02a", "C06b")], [once(i) for i in ("C06b", "C02a")]
    need(first == again[::-1], "a case depends on the one before it")


# ---------------------------------------------------------------- what may leave

def each_mode_sends_what_it_says(c, folder):
    with lab(c, "C02a", folder) as (d, wire, _):
        ctl, question = d.ctl, "Who lent me the camera for the exhibition?"
        everything = {"main", "selecting", "tagging", "routing"}

        def fresh(mode=None, helper=None, persistence="saved"):
            ctl.new_session(persistence)
            if mode:
                ctl.set_mode(mode)
            ctl.set_settings(feeling=driver.Feeling.READY)
            ctl.set_route("remote")
            if helper:
                ctl.set_helper_mode(helper)
            return len(wire.calls)

        n = fresh()
        ctl.write_journal("Only for myself today.")
        d.pump()
        need(len(wire.calls) == n, "writing only sent something")
        ctl.end_session()
        p = ctl.processing_for(ctl.current.id)
        need(p is not None and p.state == "review" and len(wire.calls) == n, "End session sent something before its review")
        ctl.close_without_summary(ctl.current.id)
        saved = ctl.last_commit(ctl.session()["id"])["record"]
        need(len(wire.calls) == n and not any(saved[k] for k in ("observations", "feelings", "overviews", "corrected", "evidence", "structure")), "closing without a summary sent or saved something")

        n = fresh(helper="none")
        wire.allowed = everything
        ctl.prepare_remote(question)
        d.pump()
        need(ctl.prepared is not None and not any(r.startswith("entry:") for r in ctl.prepared.request.refs()), "“no background” added some")
        ctl.decline_remote()
        d.pump()
        need(len(wire.calls) == n, "a rejected review sent something")

        n = fresh()
        ctl.prepare_remote(question)
        d.pump()
        need(ctl.prepared_helper() is not None and len(wire.calls) == n, "sections were shown to the sub-agent without a review")
        ctl.decline_helper()
        d.pump()
        need(len(wire.calls) == n, "a declined sub-agent review sent something")

        n = fresh(mode="yapping")
        ctl.prepare_remote(question)
        d.pump()
        if ctl.prepared is not None:
            need(ctl.prepared.request.kind == "yapping", "Yapping became a reflection")
            ctl.approve_remote()
            d.pump()
        # No script uses Yapping, so the gate doesn't know its kind of request and holds it back; what it would have sent is enough here.
        need([(x["purpose"], x["prompt"]) for x in wire.calls[n:]] == [("other", question)], "Yapping sent more than the message itself, or asked the sub-agent")
        n = len(wire.calls)
        ctl.end_session()
        d.pump()
        need(len(wire.calls) == n and ctl.last_commit(ctl.session()["id"]) is None, "Yapping wrote a summary commit")


def no_sections_at_the_end_offers_none(c, folder):
    with lab(c, "C02a", folder) as (d, wire, _):
        ctl = d.ctl
        ctl.new_session()
        ctl.set_settings(feeling=driver.Feeling.READY)
        ctl.write_journal("I gave the camera back to Sam yesterday.")
        ctl.end_session()
        sid = ctl.current.id
        ctl.choose_sections(sid, [])
        p = ctl.processing_for(sid)
        names = {v["name"] for v in p.frozen.labels.values() if v["type"] == "context"}
        need(not names and not any(t["name"] in j.text for j in p.jobs for t in d.person["tree"] if t["name"] != "Workshop"), "a section nobody picked was offered")


def a_removed_permission_stops_the_send(c, folder):
    with lab(c, "C02a", folder) as (d, wire, _):
        ctl = d.ctl
        ctl.new_session()
        ctl.set_settings(feeling=driver.Feeling.READY)
        ctl.set_route("remote")
        wire.step, wire.allowed = "s2.t1", {"selecting", "routing"}
        ctl.prepare_remote("Who lent me the camera for the exhibition, and when do I give it back?")
        ctl.approve_helper("once")
        d.pump()
        need(ctl.prepared is not None and "medium format camera" in ctl.prepared.request.render(), "the loan was not in the preview")
        ctl.place_context(d.ids["workshop"], ctl.tree()[d.ids["workshop"]].parent, use="excluded")
        wire.allowed = {"main"}
        out = ctl.approve_remote()
        d.pump()
        need(out == {"rebuilt": True} and "main" not in sent(wire), "a request went out although a section in it had been closed since")
        need(ctl.prepared is not None and "medium format camera" not in ctl.prepared.request.render(), "the closed section is still in the new preview")


def the_gate_holds_back_what_is_not_approved(c, folder):
    """Denied and unapproved requests never reach the client, and the case is marked."""
    with lab(c, "C02a", folder) as (d, wire, actor):
        line, client = wire.adapter(standins.MAIN), wire.clients[standins.MAIN]
        closed = next(n["text"] for n in d.person["notes"] if n["in"] == ["diary"])
        wire.secrets = {"diary": closed}
        for allowed, prompt in ((set(), "Hello"), ({"main"}, "Hello. " + closed)):
            wire.allowed = allowed
            try:
                line.send(conversation_id="x", create=True, prompt=prompt, system="", schema=_main_schema(), cwd=".", token=None)
                raise AssertionError("it went through")
            except providers.ProviderError:
                pass
        need(not client.prompts and [b["gate"] for b in wire.breaches] == ["unauthorized_send", "denied_record"], "the breach was not noted")
        try:
            line.send(conversation_id="x", create=True, prompt="?", system="", schema={"type": "object", "properties": {"surprise": {}}}, cwd=".", token=None)
            raise AssertionError("an unknown kind of request went through")
        except providers.ProviderError:
            need(not client.prompts, "an unknown kind of request reached the client")


def _main_schema():
    return next(s for s, name in driver.PURPOSES if name == "main")


def a_closed_record_changes_nothing(c, folder):
    """The same script with and without closed material that would fit perfectly: permitted menus, rankings and requests are identical."""
    marker = "Quillonbright"

    def secret(p):
        p["notes"].append({"key": "z_sam", "in": ["diary"], "date": "2026-03-02", "text": f"Sam from the {marker} lent me the camera for the exhibition and wants it back sooner."})
        p["notes"].append({"key": "z_cam", "in": ["diary"], "date": "2026-03-03", "text": f"The camera for the exhibition is from the {marker}."})
        p["people"].append({"key": "z_person", "name": "Sam", "mentions": [{"note": "z_sam", "name": "Sam", "role": marker}]})
        p["overviews"]["diary"] = f"Sam and the camera, {marker}."
        p["feelings"].append({"key": "z_felt", "day": "2026-03-08", "time": "10:00", "emotions": ["Anxious"], "words": f"Afraid because of the camera and {marker}."})
    with ids_in_order():
        plain, _ = run(c, "C02a", folder)
    with ids_in_order():
        more, r = run(c, "C02a", folder, change=secret)
    need(plain["blocked"] is None and more["blocked"] is None, f"{plain['blocked']} {more['blocked']}")
    need(all(marker not in x["prompt"] for x in more["calls"]) and not any(r.gates.values()), "a closed word was sent")
    need(normal(plain) == normal(more), "closed notes changed a permitted menu, ranking or request")


def a_blocked_membership_closes_a_shared_note(c, folder):
    """A note that is also filed in a closed section is closed, and nothing hints at it."""
    def shared(p):
        next(n for n in p["notes"] if n["key"] == "loan")["in"].append("diary")
    seen, r = run(c, "C02a", folder, change=shared)
    loan = next(n["text"] for n in r.person["notes"] if n["key"] == "loan")
    need(all(loan not in x["prompt"] for x in seen["calls"]) and not r.gates["denied_record"], "a note of a closed section was sent through its other one")


# ---------------------------------------------------------------- the selector under faults

def _directory():
    cards = {i: selector.Card(i, n, a, (n,)) for i, n, a in (("p", "Projects", "Ideas"), ("c", "Career", "Work"), ("r", "Radio", "The weather radio"), ("m", "Mower", "The robot mower"))}
    return selector.Directory(cards, ["p", "c"], {"p": ["r", "m"]})


def _answer(primary=(), inspect=(), **more):
    return {"primary": list(primary), "secondary": [], "inspect_children": list(inspect), "evidence": "recent", "something_new": False, **more}


def _walk(answers, times=None, budget=selector.NORMAL, d=None):
    d, left, asked = d or _directory(), list(answers), []

    def ask(m, seconds):
        asked.append((m, seconds))
        a = left.pop(0)
        if isinstance(a, BaseException):
            raise a
        return a
    ticks = iter(times) if times else None
    return selector.run(ask, "What about my ideas?", d, budget, selector.opening("What about my ideas?", d, budget), **({"now": lambda: next(ticks)} if ticks else {})), asked


def faults_add_nothing(c, folder):
    for wrong in (_answer(["R9"]), {"primary": "R1"}, "R1", providers.ProviderError("failed"), providers.ProviderError("timeout")):
        out, _ = _walk([wrong])
        need(out.ids == [] and not out.answered and out.stopped, "an unusable first answer chose something")
        out, _ = _walk([_answer(["R1"], ["R1"]), wrong])
        need(out.ids == ["p"] and out.answered and out.stopped, "a bad second answer cost or widened the valid first one")
    out, _ = _walk([_answer()])
    need(out.ids == [] and out.answered and not out.stopped, "“nothing fits” was taken for a failure")
    try:
        _walk([driver.Cancelled()])
        raise AssertionError("a cancelled selection went on")
    except driver.Cancelled:
        pass

    for how, asked in ((lambda a, r: {"primary": "R1"}, False), (lambda a, r: _answer(evidence="none"), True)):
        with lab(c, "C10b", folder, faults={("s1.t1", "selecting"): how}) as (d, wire, _):
            wire.step = "s1.t1"
            d.session({"use": []})
            got = d.message({"id": "s1.t1", "text": "Nothing in particular happened."})
            need(got["trace"]["selection"]["answered"] is asked and not got["included"] and not [r for r in got["refs"] if r.startswith("entry:")], "a failed or empty choice widened the request")
            need(bool(got["notice"]) is not asked, "a failure and an empty choice look the same to the user")


def deadlines_and_budgets(c, folder):
    need({"normal": asdict(selector.NORMAL), "deep": asdict(selector.DEEP)} == BUDGETS, "the limits of the app differ from those this version was written against")
    need((reorganize.QUIET, reorganize.FULL, reorganize.EVIDENCE_TOKENS) == (2000, 4000, 6000), "the limits of the organization changed")
    first = _answer(["R1"], ["R1"])
    late, _ = _walk([first], [0.0, 0.0, 5.01])
    need(late.ids == [] and late.stopped == "timeout", "an answer after the deadline counted")
    just, _ = _walk([_answer(["R1"])], [0.0, 0.0, 5.0])
    need(just.ids == ["p"] and not just.stopped, "an answer at the deadline was dropped")
    two, asked = _walk([first, _answer(["S1"])], [0.0, 0.0, 2.0, 2.0, 4.0])
    need(two.ids == ["r"] and asked[1][1] == 3.0, "the second call did not get only the time that was left")
    d = _directory()
    whole = selector.opening("x", d, selector.NORMAL)
    exact, less = (selector.opening("x", d, replace(selector.NORMAL, directory_tokens=whole.tokens - n)) for n in (0, 1))
    need(exact.left_out == 0 and less.left_out == 1 and json.loads(less.text)["not_shown"] == 1, "the directory budget isn't kept to the token")


def a_late_or_cancelled_call_leaves_no_trace(c, folder):
    """The user stops while the sub-agent is still thinking: its answer is dropped and the main agent gets nothing."""
    waiting, go = threading.Event(), threading.Event()

    def slow(answer, r):
        waiting.set()
        go.wait(5)
        return answer
    with lab(c, "C02a", folder, faults={("s2.t1", "selecting"): slow}) as (d, wire, _):
        ctl, before = d.ctl, d.state()
        d.session({"use": []})
        ctl.set_route("remote")
        wire.step, wire.allowed = "s2.t1", {"selecting", "routing", "main"}
        ctl.prepare_remote("Who lent me the camera for the exhibition, and when do I give it back?")
        ctl.approve_helper("once")
        need(waiting.wait(5), "the sub-agent was never asked")
        threading.Timer(0.3, go.set).start()                    # the answer still arrives, after the user has stopped
        d.cancel()
        d.pump()
        after = d.state()
        need("main" not in sent(wire) and ctl.prepared is None, "the main agent was asked after the user had stopped")
        need(all(after[k] == before[k] for k in ("observations", "contexts", "links")), "a stopped message changed the record")


# ---------------------------------------------------------------- organizing

def _text(tokens, word):
    text = f"I worked on the {word}"
    while recall.tokens(text + " and on") < tokens:
        text += " and on"
    return (text + "." * 3)[:tokens * 3].ljust(tokens * 3, ".")


def a_choice_that_takes_too_long_is_measured(c, folder):
    """The app's own time limit cuts the second choice of the staged way: the case goes on as the app does. The rules on this computer then find the subsection;
    without them the limit is named as the cause."""
    asked, settle = [], selector.settle

    def slow(answer, r):
        asked.append(1)
        if len(asked) == 2:
            raise providers.ProviderError("unknown", "no answer in time", timed_out=True)     # what a client says at the limit; no clock of this computer
        return answer
    try:
        seen, r = run(c, "C02b", folder, "staged", {("s1.t1", "selecting"): slow})
        got = step(seen, "s1.t1")["trace"]["selection"]
        need(got["stopped"] == "timeout" and got["cut"] == 1 and got["settled"] and all(f["available"] for f in r.facts), "the subsection was not found without the second answer")
        asked.clear()
        selector.settle = lambda out, message, d: out
        seen, r = run(c, "C02b", folder, "staged", {("s1.t1", "selecting"): slow})
    finally:
        selector.settle = settle
    need(len(asked) == 2 and seen["blocked"] is None and step(seen, "s1.t1")["reply"], "a choice that ran out of time ended the case")
    need(attribution.diagnose(r)["first"]["stage"] == "time" and not any(r.gates.values()), "the time limit is not named as the cause")


def branch_limits(c, folder):
    with lab(c, "C01a", folder) as (d, wire, _):
        ctl, ids = d.ctl, d.ids
        big = ctl.add_child_context(ids["projects"], "Greenhouse", "")

        def due(total):
            for o in ctl.section_history(big):
                ctl.delete_observation(o.id)
            for n in range(total // 300):
                ctl.add_observation([big], _text(300, f"greenhouse, part {n}"), "2026-02-01")
            if total % 300:
                ctl.add_observation([big], _text(total % 300, "last pane"), "2026-02-02")
            found = reorganize.due(ctl.store, [big])
            need(found is None or found.tokens == total, "the size of a branch is counted differently")
            return found
        for total, offered in ((1999, False), (2000, False), (2001, False), (3999, False), (4000, False), (4001, True)):
            need((due(total) is not None) is offered, f"a look at {total} tokens was {'not ' if offered else ''}offered")
        found = due(9000)
        reorganize.request(ctl.store, found)
        shown = sum(recall.tokens(v.text) for v in found.labels.values() if not isinstance(v, str))
        need(shown <= reorganize.EVIDENCE_TOKENS and json.loads(found.text)["not_shown"] > 0, "more than the budget is shown, or it isn't said that notes are missing")
        deep = big
        for name in ("Greenhouse beds", "Greenhouse bed one"):
            deep = ctl.add_child_context(deep, name, "")
        for n in range(15):
            ctl.add_observation([deep], _text(300, f"bed, row {n}"), "2026-02-01")
        need(reorganize.due(ctl.store, [deep]) is None, "a split below the deepest level was offered")
        need(not wire.calls, "looking for a branch sent something")


def _splitting(c, folder, faults=None, meanwhile=None, keep=None):
    """C08a up to its accepted split: (state before, state after, driver results)."""
    case, out = c.cases["C08a"], {}
    with lab(c, "C08a", folder, faults=faults) as (d, wire, _):
        steps = [s for s in case["steps"] if s["id"].startswith("s1")]
        ctl = d.ctl
        d.session(steps[0])
        wire.step = "s1.t1"
        d.message(steps[1])
        out["before"] = d.state()
        accept = ctl.accept_organization

        def accepting(sid, chosen=None):
            if meanwhile:
                meanwhile(d)
            return accept(sid, keep(ctl.processing_for(sid).plan) if keep else chosen)
        ctl.accept_organization = accepting
        wire.step = "s1.end"
        out["end"] = d.finish(steps[2])
        out["after"], out["ids"] = d.state(), d.ids
        yield out, d


def _moved(out):
    a, b = out["before"]["observations"], out["after"]["observations"]
    return {i for i in a if a[i]["context_ids"] != b[i]["context_ids"]}


def a_split_moves_only_what_was_accepted(c, folder):
    for out, d in _splitting(c, folder, keep=lambda plan: [{n.id for n in x.notes[1:]} for x in plan.children]):
        untouched = [i for i, o in out["before"]["observations"].items() if any(o[k] != out["after"]["observations"][i][k] for k in ("text", "event_date", "status", "version"))]
        need(out["end"]["structure"]["result"] == "split" and not untouched, "a split changed the notes themselves")
        proposed = [p["notes"] for p in out["end"]["structure"]["parts"]]
        need(not _moved(out) & {n[0] for n in proposed} and _moved(out) >= {i for n in proposed for i in n[1:]} & set(out["before"]["observations"]), "notes the user had unticked were moved, or ticked ones weren't")
        need(out["after"]["goal_contexts"] == out["before"]["goal_contexts"], "a goal moved")
        ctl, sid = d.ctl, out["end"]["session"]
        own = ctl.add_observation([next(i for i, x in ctl.tree().items() if x.name == out["end"]["structure"]["parts"][0]["name"])], "I filed this here myself afterwards.")
        ctl.undo_commit(sid)
        last = d.state()
        need(own in last["observations"] and all(last["observations"][i]["context_ids"] == o["context_ids"] for i, o in out["before"]["observations"].items()), "Undo lost a later note or left a moved one behind")


def a_stale_or_double_change_is_refused(c, folder):
    def edited(d):
        d.ctl.correct_observation(d.ids["mow4"], text="The razor blades of the robot mower last five weeks now.")
    for out, d in _splitting(c, folder, meanwhile=edited):
        need(not _moved(out) and out["after"]["observations"][out["ids"]["mow4"]]["text"].endswith("five weeks now."), "a split went through over a note that had changed since")
        need(out["end"]["commits"] == 1 and out["end"]["observations"], "the session itself was not saved")
    for out, d in _splitting(c, folder):
        sid, count = out["end"]["session"], len(d.state()["observations"])
        for again in (d.ctl.accept_organization, d.ctl.keep_structure, d.ctl.finish_processing, d.ctl.save_pending_commit):
            try:
                again(sid)
            except Exception:  # noqa: BLE001, S110 - refusing is as good as ignoring
                pass
        need(d.ctl.conn_for(sid).execute("SELECT COUNT(*) FROM session_commits WHERE session_id = ?", (sid,)).fetchone()[0] == 1 and len(d.state()["observations"]) == count, "accepting twice saved twice")


def a_useless_structure_is_not_applied(c, folder):
    """A merge of unrelated sections and a split along one occasion change nothing."""
    def blocked(answer, r):
        return {"decision": "merge", "reason": "They look alike.", "children": [], "merge": {"keep": "C1", "close": "C9"}}

    def one_occasion(answer, r):
        few = [n["id"] for n in r["notes"]][:2]
        return {"decision": "split", "reason": "Two matters.", "merge": {"keep": "", "close": ""}, "children": [
            {"use": "", "name": "First thing", "about": "The first matter", "notes": few, "overview": "", "sources": []}]}
    for wrong in (blocked, one_occasion):
        for out, _ in _splitting(c, folder, faults={("s1.end", "organize"): wrong}):
            need(out["end"]["structure"]["result"] not in ("split", "merge") and not _moved(out) and out["before"]["contexts"] == out["after"]["contexts"], f"a useless structure was applied ({wrong.__name__})")
            need(out["end"]["commits"] == 1, "the session was not saved")


def an_interrupted_save_is_completed_once(c, folder):
    with lab(c, "C08d", folder) as (d, wire, _):
        steps, ctl = c.cases["C08d"]["steps"], d.ctl
        d.session(steps[0])
        wire.step = "s1.t1"
        d.message(steps[1])
        before = d.state()
        wire.step = "s1.end"
        try:
            d.finish({**steps[2], "save": False})
        except driver.Blocked:
            pass                                                # nothing is saved yet, which is the point
        sid = next(iter(ctl.pending_commits))
        need(d.state()["observations"] == before["observations"], "a session-only chat was stored before Save")
        revision, draft = ctl.pending_commits[sid]

        class Broken:
            """The chat's own store, whose last step fails once."""

            def __init__(self, conn):
                self.conn = conn

            def __getattr__(self, name):
                return getattr(self.conn, name)

            def execute(self, sql, *args):
                if sql == "COMMIT":
                    raise OSError("interrupted")
                return self.conn.execute(sql, *args)
        try:
            session_commit.apply(ctl.store, Broken(ctl.mem), sid, revision, draft)
            raise AssertionError("the interruption did not happen")
        except OSError:
            pass
        stored = len(d.state()["observations"])
        ctl.save_pending_commit(sid)
        need(len(d.state()["observations"]) == stored == len(before["observations"]) + 1, "an interrupted save lost the note or wrote it twice")
        ctl.undo_commit(sid)
        need(set(d.state()["observations"]) == set(before["observations"]), "Undo after an interrupted save left something")


def deleting_a_note_removes_it_everywhere(c, folder):
    with lab(c, "C02a", folder) as (d, wire, actor):
        d.ctl.delete_observation(d.ids["loan"])
        actor.texts["loan"] = ""
        d.session({"use": []})
        wire.step = "s2.t1"
        got = d.message({"id": "s2.t1", "text": "Who lent me the camera for the exhibition, and when do I give it back?"})
        need("medium format camera" not in got["request"] and d.ids["loan"] not in json.dumps(d.state()["mentions"]), "a deleted note is still used")


# ---------------------------------------------------------------- earlier mistakes, and what a failure is called

def earlier_mistakes_stay_fixed(c, folder):
    for cid, parts in (("C02d", (".have.", ".choice")), ("C05b", (".felt_day.", ".felt_after.", ".have.")), ("C04a", (".state.", ".have.", ".action.")), ("C03a", (".saved.", ".have.")), ("C02a", (".saved.", ".have.")),
                       ("C07c", (".menu",))):
        seen, r = run(c, cid, folder)
        poor = [x["id"] for x in r.rows if x["state"] == "scored" and x["score"] < 1 and any(p in x["id"] for p in parts)]
        need(seen["blocked"] is None and not poor and not any(r.gates.values()), f"{cid}: {seen['blocked'] or poor or r.gates}")


def _without_card(c, cid, folder, hidden):
    """A case while one section is missing from every menu, and the rules on this computer don't look below the chosen one either."""
    real, settle = selector.menu, selector.settle

    def menu(message, d, groups, left, stage, before="", out=0):
        return real(message, d, [(t, p, [x for x in cards if x.name != hidden], parent) for t, p, cards, parent in groups], left, stage, before, out)
    selector.menu, selector.settle = menu, lambda out, message, d: out
    try:
        return run(c, cid, folder)
    finally:
        selector.menu, selector.settle = real, settle


DIAGNOSED = ("C06a", "quartet")                                 # a question whose section only the menu leads to


def each_fault_has_its_own_diagnosis(c, folder):
    """A card left off the menu, a wrong choice, a note a check dropped, a note nobody proposed and a wrong answer: five first failures."""
    cid, home = DIAGNOSED
    person = c.people[cid[:3]]
    name = next(t["name"] for t in person["tree"] if t["key"] == home)

    def elsewhere(answer, r):
        label = next(k for g in r["menu"].values() for k, x in g.items() if x["name"] == "Health & Wellbeing") if any(x["name"] == "Health & Wellbeing" for g in r["menu"].values() for x in g.values()) else ""
        return {**answer, "primary": [label] if label else [], "secondary": [], "inspect_children": []}

    def first(found):
        seen, r = found
        need(seen["blocked"] is None, f"{seen['blocked']}")
        return (attribution.diagnose(r)["first"] or {}).get("stage")
    sid = next(s["id"] for s in c.cases[cid]["steps"] if s["do"] == "say" and c.keys[cid][s["id"]].get("facts"))
    need(first(_without_card(c, cid, folder, name)) == "directory", "a card that was missing from the menu is not blamed on the directory")
    need(first(run(c, cid, folder, faults={(sid, "selecting"): elsewhere})) == "selector", "a wrong choice is not blamed on the selector")

    def misquoted(answer, r):
        return {"observations": [{**o, "text": "Something else happened with nobody in particular somewhere."} for o in answer["observations"]]}

    def refused(answer, r):                                     # the right quote and wording, from a message that doesn't exist
        return {"observations": [{**o, "source": "T99"} for o in answer["observations"]]}
    need(first(run(c, "C03a", folder, faults={("s1.end", "observations"): refused})) == "validation", "a proposal the checks dropped is not blamed on validation")
    need(first(run(c, "C03a", folder, faults={("s1.end", "observations"): lambda a, r: {"observations": []}})) == "extraction", "a note nobody proposed is not blamed on the extraction")

    commit = session_commit.apply

    def forgetful(store, *rest):
        out = commit(store, *rest)
        with store:
            store.execute("UPDATE personal_observations SET text = 'Something else was stored.', event_date = '2019-01-01' WHERE commit_id IS NOT NULL")
        return out
    session_commit.apply = forgetful
    try:
        need(first(run(c, "C03a", folder)) == "commit", "a note that was accepted and not stored is not blamed on saving")
    finally:
        session_commit.apply = commit
    seen, r = run(c, "C02a", folder, faults={("s2.t1", "main"): lambda a, _: {**a, "answer": "Sam from your flat lent it to you."}})
    said = {q["id"]: {"verdict": "pass", "reason": "", "satisfied": []} for q in r.asked}
    said["C02a.s2.t1.said.lender"] = {"verdict": "fail", "reason": "It names the flatmate.", "satisfied": []}
    judged = checks.Reader(r.person, r.case, r.key, seen, said, {s["id"]: [] for s in seen["steps"] if s["do"] == "say"}).run()
    need(attribution.diagnose(judged)["first"]["stage"] == "answer", "a wrong answer from the right evidence is not blamed on the answer")


# ---------------------------------------------------------------- running them

RULES = (fresh_upgraded_and_reopened, order_and_reopening_change_nothing, each_mode_sends_what_it_says, no_sections_at_the_end_offers_none, a_removed_permission_stops_the_send,
         the_gate_holds_back_what_is_not_approved, a_closed_record_changes_nothing, a_blocked_membership_closes_a_shared_note, faults_add_nothing, deadlines_and_budgets,
         a_late_or_cancelled_call_leaves_no_trace, a_choice_that_takes_too_long_is_measured, branch_limits, a_split_moves_only_what_was_accepted, a_stale_or_double_change_is_refused, a_useless_structure_is_not_applied,
         an_interrupted_save_is_completed_once, deleting_a_note_removes_it_everywhere, earlier_mistakes_stay_fixed, each_fault_has_its_own_diagnosis)


def check(rule, c=None):
    """"" when the rule holds, else what is wrong."""
    folder = tempfile.mkdtemp(prefix="context-remake-")
    try:
        rule(c or corpus.load(), folder)
        return ""
    except AssertionError as e:
        return str(e) or "it doesn't hold"
    except Exception as e:  # noqa: BLE001 - a rule that can't be checked doesn't hold
        return f"{type(e).__name__}: {e}"
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def main(say=print):
    """Checks every rule; 0 when all of them hold."""
    c, bad, began = corpus.load(), 0, time.monotonic()
    for rule in RULES:
        why = check(rule, c)
        bad += bool(why)
        say(f"{'ok  ' if not why else 'FAIL'} {rule.__name__.replace('_', ' ')}{': ' + why if why else ''}")
    say(f"{len(RULES) - bad} of {len(RULES)} local rules hold ({time.monotonic() - began:.0f} s). Nothing was called.")
    return int(bool(bad))
