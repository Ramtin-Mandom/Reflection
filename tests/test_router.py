"""The router (app/router.py) and word matching (app/matching.py): gate, rules, the sub-agent's routing answer, the
task text and splitting an answer into its parts. All names and text are synthetic."""
import json

import pytest

from app import matching, router
from app import proposals as proposals_mod

GOALS = [
    {"goal": {"id": "g-exam", "text": "Pass the statistics exam", "status": "active", "outcome": ""},
     "milestones": [{"id": "m-book", "title": "Book the exam", "criteria": "Confirmation email", "status": "open"},
                    {"id": "m-mock", "title": "Do a mock test", "criteria": "", "status": "met"}]},
    {"goal": {"id": "g-run", "text": "Run a 5k", "status": "active", "outcome": "Finish without walking"},
     "milestones": [{"id": "m-shoes", "title": "Buy running shoes", "criteria": "", "status": "open"}]},
    {"goal": {"id": "g-read", "text": "Read more novels", "status": "paused", "outcome": ""}, "milestones": []},
]
CONTEXTS = [{"id": "c-study", "name": "Study", "version": 3}]
CAT = matching.build_catalog(GOALS, CONTEXTS)


NAMES = [g["goal"]["text"] for g in GOALS]


def route(message, answer):
    return router.from_helper(answer, message, NAMES)


# ---------------------------------------------------------------- catalog and matching

def test_catalog_numbers_goals_milestones_and_contexts():
    assert CAT.labels["G1"] == {"type": "goal", "id": "g-exam", "status": "active"}
    assert CAT.labels["M2"] == {"type": "milestone", "id": "m-mock", "goal_id": "g-exam", "status": "met"}
    assert CAT.labels["M3"]["goal_id"] == "g-run" and CAT.labels["C1"]["version"] == 3
    assert "  M1 milestone of G1 [open]: Book the exam (done when: Confirmation email)" in CAT.lines
    assert "G2 goal (active): Run a 5k — outcome: Finish without walking" in CAT.lines


def test_match_score_stems_simple_endings():
    assert matching.match_score("I booked the exam", "Book the exam") == 1.0
    assert matching.match_score("bought shoes", "Buy running shoes") == pytest.approx(1 / 3)
    assert matching.match_score("went running", "Run a 5k") == 0.5          # "5k" counts, "a" doesn't
    assert matching.match_score("anything", "") == 0.0


def test_a_milestone_is_named_by_its_own_words_not_its_goals():
    # "exam" is part of the goal's name, so it doesn't point at "Book the exam"; "booked" does
    assert CAT.score("M1", "I finished one of the exam milestones") == 0.0
    assert CAT.score("M1", "I booked it") == 1.0


@pytest.mark.parametrize("message, expected", [
    ("I booked the exam!", ["M1"]),
    ("I bought the running shoes. And I booked the exam.", ["M3", "M1"]),
    ("The exam isn't booked yet", []),                   # not done
    ("I finished the statistics exam goal", []),          # about the goal, not a milestone
    ("I feel flat today", []),
])
def test_reported_milestones(message, expected):
    assert matching.reported_milestones(message, CAT) == expected


# ---------------------------------------------------------------- gate and rules

@pytest.mark.parametrize("message, expected", [
    ("Can you change that goal?", True),
    ("I booked the exam this morning", True),          # names a milestone
    ("Add a run on Sunday to my calendar", True),
    ("Send this to Dot: hello", True),
    ("remind me to stretch", True),
    ("I feel tired and a bit flat today", False),
    ("Let's pause here for now", False),
])
def test_gate(message, expected):
    assert router.gate(message, CAT.names_in(message)) is expected


@pytest.mark.parametrize("message", [
    "Send this to Dot: Hello Dot", "tell dot I'm free on Friday", "Can you ask Dot to move my gym session?",
    "I'm wiped. Put a rest day on my calendar for Friday.", "Add a 2-hour study block to my schedule on Sunday",
])
def test_explicit_dot_requests_are_ruled(message):
    assert router.rules(message).dot is True


@pytest.mark.parametrize("message", [
    "My schedule feels too full", "I wore my polka dot shirt", "That song reminds me of home",
    "remind me why I wanted this",                        # a reflection, not a reminder: only the model decides
    "remind me to be kinder to myself", "My sister said remind me to call on Monday",
])
def test_talking_about_time_is_not_ruled_a_dot_request(message):
    assert router.rules(message).dot is False


@pytest.mark.parametrize("message, expected", [
    ("Please delete my reading goal", True),
    ("Add a milestone to the running goal", True),
    ("pause the running goal for now", True),
    ("I booked the exam!", True),                         # done words and a milestone's name
    ("Let's pause here, I'm tired", False),
    ("I keep thinking about my goals", False),
])
def test_goal_rules(message, expected):
    assert router.rules(message, CAT.names_in(message)).goals is expected


# ---------------------------------------------------------------- the sub-agent's routing answer

def test_the_request_holds_the_message_and_the_goal_names_only():
    assert json.loads(router.helper_request("Pause my running goal.", NAMES)) == {"message": "Pause my running goal.",
                                                                                  "goals": NAMES}


def test_the_quotes_become_the_route():
    r = route("I'm drained. Put a rest day on my calendar and pause my running goal.",
              {"dot": "Put a rest day on my calendar", "goals": "pause my running goal"})
    assert r == router.Route(True, True, "helper", "Put a rest day on my calendar", "pause my running goal")


def test_saying_no_is_trusted_except_for_explicit_commands():
    assert route("My schedule is too full this month", {"dot": "", "goals": ""}).any() is False
    r = route("Please delete my reading goal", {"dot": "", "goals": ""})
    assert r.goals is True and r.goals_request == "Please delete my reading goal"
    # a "done" report is left to the model: a rule can't tell it from someone else's news
    assert route("My sister booked the exam hall for her wedding", {"dot": "", "goals": ""}).goals is False
    r = route("I'm fine. Send this to Dot: hi", {"dot": "", "goals": ""})
    assert r.dot is True and r.dot_request == "Send this to Dot: hi"


def test_a_quote_must_come_from_the_message():
    r = route("My calendar is a mess this week and my goals feel far away",
              {"dot": "Book a flight to Paris on Monday", "goals": ""})
    assert r.any() is False


@pytest.mark.parametrize("answer", [{"dot": True, "goals": True}, ["not", "an", "object"], None, "text", {"dot": ""}])
def test_another_format_is_refused(answer):
    with pytest.raises(ValueError):
        route("Send this to Dot: hi", answer)


def test_the_case_of_a_quote_does_not_matter():
    r = route("ugh. can you please put a run on my calendar for sunday morning",
              {"dot": "Put a run on my calendar for Sunday morning", "goals": ""})
    assert r.dot and r.dot_request == "Put a run on my calendar for Sunday morning"


def test_the_rules_route_without_a_sub_agent():
    r = router.rules("Send this to Dot: Hello Dot. Also delete my reading goal.", NAMES)
    assert r == router.Route(True, True, "rules", r.dot_request, r.goals_request)
    assert r.dot_request.startswith("Send this to Dot") and "delete my reading goal" in r.goals_request
    assert router.rules("I feel tired and a bit flat today", NAMES).any() is False


def test_route_json_round_trip_and_old_records():
    r = router.Route(True, False, "model", dot_request="Send this to Dot: hi")
    back = router.Route.from_json(r.to_json())
    assert back == r and back.dot_request == "Send this to Dot: hi"
    assert router.Route.from_json({"handled": [], "expect": []}) == router.Route()      # an earlier app record
    assert router.Route.from_json(None) == router.Route()


# ---------------------------------------------------------------- what the answering model is asked

def test_task_text_for_each_route():
    assert router.task_text(router.Route()) == ""
    assert router.task_text(router.Route(dot=True)) == router.DOT_TASK
    quoted = router.task_text(router.Route(dot=True, dot_request="Put a run on Sunday on my calendar."))
    assert quoted == router.DOT_TASK + ' Their request: "Put a run on Sunday on my calendar."'
    both = router.task_text(router.Route(True, True))
    assert router.DOT_TASK in both and router.GOALS_TASK in both
    assert router.DOT_REVIEW_TASK in router.task_text(router.Route(dot=True), review_dot=True)
    assert router.OUTPUT_SCHEMA["required"] == ["answer", "dot", "proposals"]


# ---------------------------------------------------------------- splitting the answer

LABELS = CAT.labels


def blank(**kw):
    base = {"kind": "", "target": "", "change": "", "text": "", "replaces": "", "title": "", "outcome": "",
            "contexts": [], "milestones": [], "remove": [], "status": "", "note_kind": "", "reason": "r"}
    return base | kw


def test_split_puts_each_part_in_its_place():
    data = {"answer": " That was a lot. ", "dot": "Please add a rest day on Friday.",
            "proposals": [blank(kind="goal_status", target="G2", status="paused")]}
    out = router.split(data, router.Route(True, True), LABELS)
    assert out.answer == "That was a lot." and out.dot == "Please add a rest day on Friday."
    assert [p["kind"] for p in out.proposals] == ["goal_status"] and out.missing == []


def test_split_drops_parts_the_route_did_not_ask_for():
    data = {"answer": "Okay.", "dot": "Book me a holiday.", "proposals": [blank(kind="goal_delete", target="G3")]}
    out = router.split(data, router.Route(), LABELS)
    assert out.dot == "" and out.proposals == [] and out.missing == []
    kept = router.split(data | {"proposals": [blank(kind="goal_note", target="G1", note_kind="note", text="n")]},
                        router.Route(), LABELS, suggestions=True)      # a remote answer may suggest a note
    assert [p["kind"] for p in kept.proposals] == ["goal_note"] and kept.dot == ""


def test_split_falls_back_to_the_users_own_request_for_dot():
    r = router.Route(dot=True, dot_request="Put a rest day on my calendar for Friday.")
    out = router.split({"answer": "Okay.", "dot": "", "proposals": []}, r, LABELS)
    assert (out.dot, out.dot_from_request, out.missing) == ("Put a rest day on my calendar for Friday.", True, [])
    assert router.dot_card(out.dot, True)["payload"]["from_request"] is True


def test_split_turns_missing_parts_into_notices():
    out = router.split({"answer": "Okay.", "dot": " ", "proposals": []}, router.Route(True, True), LABELS)
    assert [m["payload"]["title"] for m in out.missing] == ["No message for Dot", "The change wasn't drafted"]


@pytest.mark.parametrize("bad", [None, "text", {"answer": ""}, {"dot": "x"}, {"answer": 3}])
def test_split_needs_an_answer(bad):
    with pytest.raises(proposals_mod.ProposalError):
        router.split(bad, router.Route(dot=True), LABELS)


def test_split_reads_the_earlier_reply_key():
    assert router.split({"reply": "Hi.", "proposals": []}, router.Route(), LABELS).answer == "Hi."


def test_dot_card():
    assert router.dot_card("Hello Dot") == {"kind": "dot_message", "payload": {
        "text": "Hello Dot", "reason": "You asked for this.", "state": ""}}
