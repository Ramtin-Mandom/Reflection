"""Connections between contexts: how one is suggested, accepted, followed, ignored and withdrawn.
Temporary storage, fake providers, synthetic text only."""
import pytest

from app import eligible, links_repo
from app.controller import Controller
from app.domain import Depth, Feeling
from fakes import FakeProvider, Helper, adapters, end_session, observe, seen, settle, use_agents

pytestmark = pytest.mark.integration
AFRAID = "I put off showing the prototype because I was afraid of being judged."
WHEN = "showing an unfinished prototype to others"
CUE = "Tomorrow I should be showing the prototype to my group."


@pytest.fixture(params=[True, False], ids=["compact", "staged"])
def env(tmp_path, request):
    main, helper = FakeProvider(), Helper()
    ctl = Controller(str(tmp_path), adapters=adapters(main, helper))
    use_agents(ctl)
    ctl.set_up_tree()
    ctl.compact_directory = request.param
    ctl.set_pref("context_links", "1")
    ctl.set_settings(feeling=Feeling.LOST)
    at = {n.name: n.id for n in ctl.tree().values()}
    at["Reflection"] = ctl.add_child_context(at["Projects & Aspirations"], "Reflection", "The journal app and its demos")
    at["Judgment"] = ctl.add_child_context(at["Self & Identity"], "Judgment", "Being afraid of what others think")
    yield ctl, main, helper, at
    ctl.shutdown()


def link(verdict="propose", when=WHEN, support=("N1",), contrary=()):
    def answer(r):
        return {"decisions": [{"new_id": n["id"], "action": "create", "earlier_id": "", "occasion": ""} for n in r["new"]],
                "links": [{"pair": x["id"], "verdict": verdict, "when": when, "support": list(support), "contrary": list(contrary)} for x in r.get("links", [])]}
    return answer


def tell(ctl, helper, at, text, note, compare):
    if ctl.session() and ctl.session()["state"] == "reviewed":
        ctl.new_session()
        ctl.set_settings(feeling=Feeling.LOST)
    for name in ("Reflection", "Judgment"):
        ctl.select_context(at[name])
    ctl.write_journal(text)
    helper.found = {"observations": observe(note), "compare": compare}
    sid = end_session(ctl, more=("compare",))
    return sid, ctl.last_commit(sid)["record"]


def both(text, **kw):
    return seen(text, ["Reflection", "Judgment"], **kw)


def ask(ctl, helper, text, picks=("Projects & Aspirations", "Reflection", "N:Judgment")):
    """A new session with one message. Returns the names of the sections in the request."""
    ctl.new_session()
    ctl.set_settings(feeling=Feeling.LOST)
    ctl.set_route("remote")
    helper.picks = list(picks)
    ctl.prepare_remote(text)
    settle(ctl)
    if ctl.helper_prepared:
        ctl.approve_helper()
        settle(ctl)
    return [ctl.context(i)["name"] for i in ctl.prepared.request.context_ids()]


def test_a_stated_connection_is_offered_accepted_followed_on_its_cue_and_nowhere_else(env):
    ctl, main, helper, at = env
    sid, rec = tell(ctl, helper, at, AFRAID, both(AFRAID, connects=True), link())
    [x] = ctl.links()
    assert rec["links"] == 1 and x["status"] == "proposed" and x["direct"] and x["scope"] == WHEN
    # Only the sub-agent's idea so far: nothing of it is used.
    assert ask(ctl, helper, CUE) == ["Reflection"]
    assert all("connected, and may fit this message" not in m["menu"] for m in helper.menus())
    ctl.decide_link(x["id"], "active")
    assert set(ask(ctl, helper, CUE)) == {"Reflection", "Judgment"}
    assert "connected, and may fit this message" in helper.menus()[-1]["menu"]
    assert ("Self & Identity → Judgment", f"Connected with Reflection: {WHEN}") in ctl.prepared.reasons.values()
    # A server error of the same demo has nothing to do with it.
    assert "Judgment" not in ask(ctl, helper, "The prototype shows a server error since the outage.")
    # Declining it in between: the prepared request is not sent as it was.
    ask(ctl, helper, CUE)
    ctl.decide_link(x["id"], "declined")
    assert ctl.approve_remote() == {"rebuilt": True} and len(main.calls) == 0


def test_repeating_it_adds_nothing_and_withdrawing_its_only_source_ends_it(env):
    ctl, main, helper, at = env
    _, rec = tell(ctl, helper, at, AFRAID, both(AFRAID, connects=True), link())
    [x] = ctl.links()
    ctl.decide_link(x["id"], "active")
    _, again = tell(ctl, helper, at, AFRAID, both(AFRAID, connects=True), link())
    [x] = ctl.links()
    assert again["observations"] == [] and len(x["support"]) == 1 and x["status"] == "active"
    oid = rec["observations"][0]
    ctl.set_observation_status(oid, "disputed")
    assert ctl.links()[0]["status"] == "suspended" and ask(ctl, helper, CUE) == ["Reflection"]


def test_one_occasion_is_not_enough_for_an_unstated_connection(env):
    ctl, main, helper, at = env
    first, second = "At the prototype demo I kept silent in front of the others.", "Showing the prototype to Ida, I blushed in front of her."
    _, rec = tell(ctl, helper, at, first, both(first), link(when="showing the prototype in front of others"))
    assert helper.asked("compare") == [] and ctl.links() == []            # one occasion can't show it, so nobody is asked
    sid, rec = tell(ctl, helper, at, second, both(second), link(when="showing the prototype in front of others", support=("N1", "E1")))
    [x] = ctl.links()
    assert rec["links"] == 1 and len(x["support"]) == 2 and not x["direct"]
    ctl.decide_link(x["id"], "active")
    ctl.delete_observation(rec["observations"][0])
    [x] = ctl.links()
    assert x["status"] == "suspended"


def test_an_exception_pauses_it_and_undo_brings_it_back(env):
    ctl, main, helper, at = env
    tell(ctl, helper, at, AFRAID, both(AFRAID, connects=True), link())
    ctl.decide_link(ctl.links()[0]["id"], "active")
    fine = "Showing the prototype to my sister was easy and fun."
    sid, _ = tell(ctl, helper, at, fine, both(fine), link("challenge", when="", support=(), contrary=("N1",)))
    [x] = ctl.links()
    assert x["status"] == "proposed" and len(x["contrary"]) == 1
    ctl.undo_commit(sid)
    [x] = ctl.links()
    assert x["status"] == "active" and x["contrary"] == []


def test_an_exception_that_fits_the_message_better_keeps_it_out(env):
    ctl, main, helper, at = env
    a = ctl.add_observation([at["Reflection"], at["Judgment"]], AFRAID)
    b = ctl.add_observation([at["Reflection"]], "Showing the prototype to my sister was easy and fun.")
    with ctl.store:
        lid = links_repo.propose(ctl.store, at["Reflection"], at["Judgment"], WHEN, [a], [b], True)
    ctl.decide_link(lid, "active")
    fits = lambda text: links_repo.fitting(ctl.store, eligible.resolve(ctl.store), text, {at["Reflection"]})  # noqa: E731
    assert fits(CUE) and not fits("Showing the prototype to my sister was fun again.")


def test_a_refused_pair_stays_refused_and_no_connection_opens_a_closed_context(env):
    ctl, main, helper, at = env
    a = ctl.add_observation([at["Reflection"], at["Judgment"]], AFRAID)
    with ctl.store:
        lid = links_repo.propose(ctl.store, at["Reflection"], at["Judgment"], WHEN, [a], (), True)
    ctl.decide_link(lid, "active")
    ctl.place_context(at["Judgment"], at["Self & Identity"], use="excluded")
    assert links_repo.fitting(ctl.store, eligible.resolve(ctl.store), CUE, {at["Reflection"]}) == {}
    ctl.place_context(at["Judgment"], at["Self & Identity"], use="auto")
    op = ctl.decide_link(lid, "blocked")
    _, rec = tell(ctl, helper, at, "I was afraid of being judged while showing the prototype on Friday.",
                  both("I was afraid of being judged while showing the prototype on Friday.", connects=True), link())
    assert rec["links"] == 0 and all("links" not in r for r in helper.asked("compare"))
    ctl.undo_decision(op)
    assert ctl.links()[0]["status"] == "active"


def test_a_split_moves_only_the_connection_its_notes_carry(env):
    ctl, main, helper, at = env
    a = ctl.add_observation([at["Reflection"], at["Judgment"]], AFRAID)
    demos, code = ctl.add_child_context(at["Reflection"], "Demos"), ctl.add_child_context(at["Reflection"], "Code")
    with ctl.store:
        lid = links_repo.propose(ctl.store, at["Reflection"], at["Judgment"], WHEN, [a], (), True)
    ctl.decide_link(lid, "active")
    from app import ledger, reorganize
    with ctl.store:
        reorganize._file(ctl.store, a, at["Reflection"], demos)
        ledger.source_changed(ctl.store, a, "op")
        links_repo.follow(ctl.store, {a: (at["Reflection"], demos)}, "op")
    found = {(x["status"], frozenset((x["a_id"], x["b_id"]))) for x in ctl.links()}
    assert found == {("suspended", frozenset((at["Reflection"], at["Judgment"]))), ("proposed", frozenset((demos, at["Judgment"])))}


def test_off_by_default_nothing_is_asked_or_used(tmp_path):
    main, helper = FakeProvider(), Helper()
    ctl = Controller(str(tmp_path), adapters=adapters(main, helper))
    use_agents(ctl)
    ctl.set_up_tree()
    ctl.set_settings(feeling=Feeling.LOST, depth=Depth.DEEP)
    at = {n.name: n.id for n in ctl.tree().values()}
    at["Reflection"], at["Judgment"] = (ctl.add_child_context(at[p], n) for p, n in (("Projects & Aspirations", "Reflection"), ("Self & Identity", "Judgment")))
    _, rec = tell(ctl, helper, at, AFRAID, both(AFRAID, connects=True), link())
    assert not ctl.links_on() and rec["links"] == 0 and helper.asked("compare") == []
    ctl.shutdown()
