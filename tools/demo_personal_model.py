"""Walks through the personal model with a fictional profile and scripted agents: permission, tagging, a short and then a
deeper background, End session, the evidence, the timeline, Undo, and what still works with no agent at all.

Everything is made up, runs in a temporary folder and sends nothing. It prints exactly what each agent would receive.

    .venv\\Scripts\\python tools\\demo_personal_model.py
"""
import sys
import tempfile
from datetime import date, timedelta

from _common import settle

from app import providers  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.domain import Feeling  # noqa: E402
from fakes import FakeProvider, Helper, adapters, observe, seen, summary, use_agents  # noqa: E402

FIRST = "I had another interview, and I can't see myself dating until I have work."
FOLLOW = "Did it already feel like this back then, after graduation?"


def title(text):
    print(f"\n=== {text}")


def block(text):
    print("\n".join("    " + line for line in text.splitlines()))


def background(prompt):
    """The context blocks of a main request, without the settings and the message."""
    return "\n".join("<<DATA " + part.split("<<END DATA>>")[0].strip() for part in prompt.split("<<DATA ")[1:]
                     if part.startswith("C"))


def expect(condition, what):
    if not condition:
        raise SystemExit(f"DEMO FAILED: {what}")
    print(f"  ok: {what}")


def timeline(ctl):
    today = date.today()
    for day, entries in ctl.mental_timeline((today - timedelta(days=2)).isoformat(), today.isoformat()):
        for e in entries:
            print(f"    {day}  {', '.join(n for n, _ in e['emotions'])}  ({e['source']}, {e['status']})  {e['words']}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    main_agent, helper = FakeProvider(), Helper()
    today, old = date.today(), date.today() - timedelta(days=400)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        ctl = Controller(folder, adapters=adapters(main_agent, helper))
        use_agents(ctl)
        title("1. The two rows in Settings")
        for role, name in (("main", "Main agent"), ("sub", "Sub-agent")):
            p = ctl.profile(role)
            print(f"  {name}: {providers.describe(providers.spec(p.provider), p.effort)}")

        title("2. A fictional profile: three contexts and two check-ins")
        ids = {n: ctl.create_context(n) for n in ("Study", "Career", "Relationships")}
        for cid in ids.values():
            ctl.select_context(cid)
        for n in range(24):
            day = (old + timedelta(days=n)).isoformat()
            ctl.add_observation([ids["Career"]], f"Career note {n}: another week of looking for work. " + "Detail. " * 12, day)
            ctl.add_observation([ids["Relationships"]], f"Dating note {n}: met someone new. " + "Detail. " * 12, day)
        ctl.add_observation([ids["Career"]], "After graduation I had no job for eight months.", "2024-07")
        ctl.add_observation([ids["Relationships"]], "After graduation I stopped dating until I had work.", "2024-08")
        ctl.add_observation([ids["Study"]], "Statistics was the hardest course.", "2025-01")
        ctl.add_check_in(emotions=["Sad"], words="A heavy morning.")
        ctl.add_check_in(emotions=["Hopeful"], words="A bright evening.")
        timeline(ctl)
        ctl.set_settings(feeling=Feeling.READY)
        ctl.set_route("remote")

        title("3. The sub-agent asks first. This is its exact input:")
        helper.tags = ["Career", "Relationships"]
        ctl.prepare_remote(FIRST)
        settle(ctl)
        for job in ctl.prepared_helper().jobs:
            block(job.text)
        expect(helper.calls == [] and main_agent.calls == [], "nothing has been sent yet")
        ctl.approve_helper("session")
        settle(ctl)
        print("  answer:", ", ".join(helper.tags))

        title("4. The main agent's background for this message (reviewed before it is sent)")
        first = ctl.prepared_request().render()
        block(background(first)[:900] + " ...")
        expect("After graduation" not in first and "Statistics" not in first, "older entries and Study stay out")
        expect("heavy morning" not in first, "check-ins stay out")
        ctl.approve_remote()
        settle(ctl)

        title(f"5. A follow-up: “{FOLLOW}”")
        helper.tags = []
        ctl.prepare_remote(FOLLOW)
        settle(ctl)
        second = ctl.prepared_request().render()
        block("\n".join(line for line in background(second).splitlines() if "After graduation" in line))
        expect("no job for eight months" in second and "stopped dating" in second,
               "both entries about that time are now eligible, and reviewed again")
        ctl.approve_remote()
        settle(ctl)

        title("6. End session: three reviewed jobs, then a second review for comparing")
        ctl.set_pref("mental_record", "1")
        ctl.set_pref("mental_helper", "1")
        ctl.write_journal("I feel hopeful about the interview. I also feel sad that dating has to wait.")

        def reports(request):
            source = next(m["id"] for m in request["messages"] if "hopeful" in m["text"])
            return {"reports": [{"source": source, "quote": q, "feelings": [f], "about": "me", "time": "now", "date": "",
                                 "certain": True} for q, f in (("I feel hopeful about the interview.", "hopeful"),
                                                               ("I also feel sad that dating has to wait.", "sad"))]}
        helper.found = {
            "summary": summary("You had another interview and linked dating to having work.", topics=["Work", "Dating"]),
            "observations": observe(seen("I can't see myself dating until I have work.", ["Career", "Relationships"])),
            "feelings": reports,
            "compare": lambda r: {"decisions": [{"note": r["new"][0]["id"], "action": "support",
                                                 "with": r["earlier"][0]["id"]}]}}
        before = len(helper.calls)
        ctl.end_session()
        sid = ctl.current.id
        jobs = ctl.processing_for(sid).jobs
        print("  waiting for review:", ", ".join(j.purpose for j in jobs))
        expect(len(helper.calls) == before, "nothing was sent when the session ended")
        ctl.approve_processing(sid, {j.purpose for j in jobs})
        settle(ctl)
        p = ctl.processing_for(sid)
        if p is not None and p.state == "review_more":
            print("  second review:", ", ".join(j.purpose for j in p.more))
            ctl.approve_more(sid, {"compare"})
            settle(ctl)
        d = ctl.commit_details(sid)
        for s in d["sections"]:
            for e in s["entries"]:
                print(f"    {s['name']}: {e['text']}")
        expect(ctl.session(sid)["state"] == "reviewed", "the session is saved in one step")

        title("7. The timeline keeps both feelings of the day")
        timeline(ctl)

        title("8. Undo")
        out = ctl.undo_commit(sid)
        print("   ", out)
        expect("I can't see myself dating until I have work." not in
               [e.text for e in ctl.section_history(ids["Career"])], "the new entry is gone; the summary stays")
        expect(len(ctl.section_history(ids["Career"])) == 25, "every earlier entry is untouched")

        title("9. The same app with no agent")
        for role in ("main", "sub"):
            ctl.set_profile(role, "")
        calls = len(helper.calls) + len(main_agent.calls)
        ctl.new_session()
        ctl.write_journal("Writing works without any agent.")
        ctl.add_check_in(emotions=["Calm"], words="Written offline.")
        ctl.end_session()
        ctl.write_summary_myself(ctl.current.id, "A summary in my own words.")
        expect(ctl.session()["state"] == "reviewed", "write, check in, end and summarize by hand")
        expect(len(helper.calls) + len(main_agent.calls) == calls, "no agent was called")
        ctl.shutdown()
    print("\nDemo finished. The temporary profile was deleted.")


if __name__ == "__main__":
    main()
