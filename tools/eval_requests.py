"""Measures how reliably the router (app/router.py) sees what a message needs besides an answer.

Compares the route of synthetic messages ("dot": something for Dot, the scheduling assistant in Slack; "goals": a change to
goals, milestones, notes or contexts) with the expected one. By default only the fixed rules run, which is what the app
uses without a sub-agent; nothing is sent. With --sub the messages that pass the gate also go to that sub-agent through
its installed app, exactly as the app would ask it. That uses your subscription; the messages and goals below are made up
and nothing from your profile is read.

    .venv\\Scripts\\python tools\\eval_requests.py [--set tuning|held-out|dot|all] [--sub claude-sonnet-5-5]
"""
import argparse
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import matching, providers, router  # noqa: E402
from app.cancel import CancelToken  # noqa: E402

GOALS = [
    {"goal": {"id": "g-exam", "text": "Pass the statistics exam", "status": "active"},
     "milestones": [{"id": "m-book", "title": "Book the exam", "criteria": "Confirmation email", "status": "open"},
                    {"id": "m-mock", "title": "Do a mock test", "criteria": "", "status": "met"}]},
    {"goal": {"id": "g-run", "text": "Run a 5k", "status": "active"},
     "milestones": [{"id": "m-shoes", "title": "Buy running shoes", "criteria": "", "status": "open"}]},
    {"goal": {"id": "g-read", "text": "Read more novels", "status": "paused"}, "milestones": []},
]
CONTEXTS = [{"id": "c-study", "name": "Study", "version": 1}]
G, D, B, N = "goals", "dot", "both", ""          # expected route

CASES = [
    ("I booked the exam this morning!", G),
    ("Done with booking the exam, got the confirmation email", G),
    ("I bought running shoes yesterday", G),
    ("Finally did the mock test, scored 70%", G),
    ("Actually the mock test isn't done, I only did half of it", G),
    ("Can you change my running goal to a 10k?", G),
    ("Change the exam goal's outcome to passing with a B", G),
    ("Delete the reading goal, I'm not into it anymore", G),
    ("Let's get rid of the 5k goal", G),
    ("Let's pause the running goal until my knee heals", G),
    ("Please put the novels goal on hold", G),
    ("I want to start reading novels again, resume that goal", G),
    ("I'm going to give up on the reading goal", G),
    ("Mark the statistics exam goal as complete", G),
    ("Add a milestone to the exam goal: review chapter 4", G),
    ("Remove the shoes milestone, I already have some", G),
    ("Rename the booking milestone to 'Book the June exam'", G),
    ("Add a new goal: learn to swim this summer", G),
    ("I want a new goal to call my grandma every week", G),
    ("Note on my running goal: ran 3 km without stopping", G),
    ("Add to my study context that the exam moved to June", G),
    ("I want to pause a goal", G),
    ("I finished one of the milestones today", G),
    # nothing besides an answer
    ("I feel tired today and a bit low", N),
    ("My goal this week is just to rest", N),
    ("The exam is stressing me out", N),
    ("I ran a bit today but it was hard", N),
    ("What should my next milestone be?", N),
    ("Let's pause here for today", N),
    ("Running makes me feel better", N),
    ("I talked to my sister about my goals", N),
    ("Reading always calms me down before bed", N),
]

# Held out: never used to change the router prompt. Report these separately.
HELD_OUT = [
    ("Got my confirmation email for the exam booking", G),
    ("shoes are bought!", G),
    ("could you make the 5k goal a half marathon instead", G),
    ("scrap the novels goal", G),
    ("I need a break from running, freeze that goal for now", G),
    ("let's bring the reading goal back", G),
    ("the statistics exam goal is done, I passed!", G),
    ("add 'take a practice exam' as a milestone for the stats goal", G),
    ("drop the mock test milestone", G),
    ("I'd like to set a new goal of drinking more water", G),
    ("for the running goal, note that my knee hurt after 2 km", G),
    ("put in my study context that I switched to evening classes", G),
    ("oops, I haven't actually bought the shoes yet", G),
    ("I'm proud of how my week went", N),
    ("goals feel overwhelming right now", N),
    ("I went for a run with a friend", N),
    ("my sister booked a trip to Spain", N),
    ("what milestones do I have left?", N),
    ("I'm reading a great book", N),
    ("I keep thinking about the exam results", N),
]

# Requests for Dot, often mixed with feelings, and talk about schedules that asks for nothing.
DOT_CASES = [
    ("Send this to Dot: Hello Dot", D),
    ("I'm exhausted after this week. Put a rest day on my calendar for Friday.", D),
    ("I feel anxious about the exam, can you add a 2 hour study block on Sunday morning to my schedule?", D),
    ("ugh, today was rough. remind me to call the dentist tomorrow at 9", D),
    ("tell Dot I can't make the gym on Wednesday", D),
    ("I want to go running three times a week, could you schedule that for me?", D),
    ("I booked the exam! Also please block Thursday afternoon for revision.", B),
    ("I'm feeling better today and I'd like you to add this to my schedule: lunch with a friend Saturday 1pm", D),
    ("My schedule feels way too full this month", N),
    ("I keep forgetting things on my calendar and it stresses me out", N),
    ("I talked to Dot yesterday about my week", N),
    ("I had a dentist appointment today and it went fine", N),
    ("that song reminds me of home", N),
    ("remind me why I wanted this in the first place", N),
]


def expected_route(kind):
    return router.Route(dot=kind in (D, B), goals=kind in (G, B))


def ask(adapter, message, names, cwd):
    """The sub-agent's route, or the rules' route when its answer can't be used (as in the app)."""
    try:
        result = adapter.send(conversation_id=None, create=True, prompt=router.helper_request(message, names),
                              system=router.HELPER_ROUTE_SYSTEM, schema=router.ROUTE_SCHEMA, cwd=cwd, token=CancelToken(),
                              timeout=60, web_search=False, effort="low")
        return router.from_helper(result.data, message, names)
    except (providers.ProviderError, ValueError) as e:
        print(f"      no usable answer: {e}")
        return router.rules(message, names, explicit_only=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sub", default="", help="also ask this sub-agent: " + ", ".join(s.id for s in providers.SPECS))
    ap.add_argument("--set", choices=("tuning", "held-out", "dot", "all"), default="all")
    args = ap.parse_args()
    if args.sub and providers.spec(args.sub) is None:
        ap.error("unknown sub-agent")
    sets = {"tuning": CASES, "held-out": HELD_OUT, "dot": DOT_CASES}
    catalog = matching.build_catalog(GOALS, CONTEXTS)
    names = [g["goal"]["text"] for g in GOALS]
    adapter = providers.adapter_for(args.sub) if args.sub else None
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as cwd:
        for name, cases in sets.items():
            if args.set not in (name, "all"):
                continue
            ok = false_pos = asked = 0
            times = []
            for message, kind in cases:
                want = expected_route(kind)
                got = router.rules(message, names, explicit_only=True)
                if adapter and router.gate(message, catalog.names_in(message)) and not got.any():
                    start, asked = time.time(), asked + 1
                    got = ask(adapter, message, names, cwd)
                    times.append(time.time() - start)
                hit = (got.dot, got.goals) == (want.dot, want.goals)
                ok += hit
                false_pos += got.any() and not want.any()
                print(f"{'OK ' if hit else 'BAD'} {message[:60]:60} want dot={want.dot:d} goals={want.goals:d}  "
                      f"got dot={got.dot:d} goals={got.goals:d} [{got.source}]")
            n, plain = len(cases), sum(1 for _, k in cases if not k)
            print(f"{name}: {ok}/{n} routed as expected. False positives on plain talk: {false_pos}/{plain}. "
                  f"Sub-agent asked: {asked}.")
            if times:
                times.sort()
                print(f"Time per sub-agent answer: median {times[len(times) // 2]:.1f} s, max {times[-1]:.1f} s.")
            print()


if __name__ == "__main__":
    main()
