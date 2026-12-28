"""Measures how Reflection schedules its agent calls, with synthetic histories in throwaway storage.

By default both agents are scripted: each call sleeps for a seeded, made-up time, so the results compare *schedules*
(main agent alone, helper jobs one after the other, two at a time) and the size of what is sent. They say nothing about
how fast or good a real provider is.

    .venv\\Scripts\\python tools\\benchmark_agents.py [--runs 12] [--json out.json]

With --live the same synthetic messages go to the real providers through their installed apps, which uses your
subscription. Nothing from your profile is read. Ask for it explicitly:

    .venv\\Scripts\\python tools\\benchmark_agents.py --live --main claude-opus-5-5 --sub claude-sonnet-5-5 --runs 3
"""
import argparse
import json
import random
import statistics
import tempfile
import threading
import time
from datetime import date, timedelta

from _common import settle

from app import agents, providers  # noqa: E402
from app.cancel import Cancelled  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.domain import Feeling  # noqa: E402
from app.jobs import run_all  # noqa: E402
from fakes import MAIN, SUB, FakeProvider, Helper, observe, seen  # noqa: E402

SCALE = 0.05                                 # 1 scripted second lasts 50 ms; results are reported in scripted seconds
HELPER_SECONDS, MAIN_SECONDS, END_SECONDS = (2.0, 5.0), (6.0, 14.0), (8.0, 20.0)      # assumptions, not measurements
MESSAGE = "I had another interview, my schedule is packed, and I wonder how my search goal is really going."      # needs both helpers
SECTIONS = ("Career", "Relationships", "Health", "Study", "Family", "Home")


class Slow:
    """Adds a scripted duration to a fake agent and records sizes and overlap."""

    def __init__(self, inner, rng, seconds):
        self.inner, self.rng, self.seconds = inner, rng, seconds
        self.sizes, self.active, self.most, self.lock = [], 0, 0, threading.Lock()

    def check(self):
        return providers.Availability(True)

    def send(self, **kw):
        with self.lock:
            self.sizes.append(len(kw["prompt"]) + len(kw["system"]))
            self.active += 1
            self.most = max(self.most, self.active)
            duration = self.rng.uniform(*self.seconds) * SCALE
        try:
            end = time.monotonic() + duration
            while time.monotonic() < end:
                if kw["token"].cancelled:
                    raise Cancelled()
                time.sleep(0.001)
            return self.inner.send(**kw)
        finally:
            with self.lock:
                self.active -= 1


def world(folder, notes, sub, main, main_id, sub_id):
    ctl = Controller(folder, adapters=lambda pid: sub if pid == sub_id else main)
    ctl.provider_status = {s.id: providers.Availability(True) for s in providers.SPECS}
    ctl.set_profile("main", main_id, "high")
    ctl.set_profile("sub", sub_id, "low")
    ctl.set_settings(feeling=Feeling.READY)
    start = date.today() - timedelta(days=notes + 30)
    for name in SECTIONS:
        cid = ctl.create_context(name)
        ctl.select_context(cid)
        for n in range(notes):
            ctl.add_observation([cid], f"{name} note {n}: a made-up entry about an ordinary day. " + "More detail. " * 6,
                                (start + timedelta(days=n)).isoformat())
    ctl.add_goal("Find work", [ctl.contexts()[0]["id"]], milestones=[{"title": "Send five applications"}])
    return ctl


def turn(ctl, mode, text):
    """One message until its answer is shown, approving both reviews at once. Returns seconds."""
    ctl.new_session()
    for c in ctl.contexts():
        ctl.select_context(c["id"])
    ctl.set_settings(feeling=Feeling.READY)
    ctl.set_route("remote")
    if mode == "main alone":
        ctl.set_helper_mode("sections")
    start = time.monotonic()
    ctl.prepare_remote(text)
    settle(ctl, 400)
    if ctl.helper_prepared:
        ctl.approve_helper("session")
        settle(ctl, 400)
    if ctl.prepared:
        ctl.approve_remote()
        settle(ctl, 400)
    if ctl.turns()[-1]["role"] != "assistant":
        raise RuntimeError("no answer")
    return time.monotonic() - start


def end_session(ctl):
    """A journal session through End session (summary, observations and feelings), without the second round."""
    ctl.new_session()
    for c in ctl.contexts():
        ctl.select_context(c["id"])
    ctl.set_settings(feeling=Feeling.READY)
    for n in range(12):
        ctl.write_journal(f"Entry {n}. I feel hopeful about the interview. " + "A made-up sentence. " * 12)
    ctl.end_session()
    sid = ctl.current.id
    start = time.monotonic()
    ctl.approve_processing(sid, {j.purpose for j in ctl.processing_for(sid).jobs}, compare=False)
    settle(ctl, 1000)
    if ctl.session(sid)["state"] != "reviewed":
        raise RuntimeError("End session did not finish")
    return time.monotonic() - start


def cancel(ctl):
    """Seconds from Stop until the app is idle again."""
    ctl.new_session()
    ctl.set_settings(feeling=Feeling.READY)
    ctl.set_route("remote")
    ctl.prepare_remote("A message that will be stopped.")
    settle(ctl)
    ctl.approve_remote()
    time.sleep(0.02)
    start = time.monotonic()
    ctl.stop()
    settle(ctl)
    return time.monotonic() - start


def spread(values):
    values = sorted(values)
    p95 = values[min(len(values) - 1, round(0.95 * (len(values) - 1)))]
    return statistics.median(values), p95


def measure(runs, live=None, sizes=("short", "long")):
    rows, limit = [], agents.run_all
    modes = (("main alone", 2), ("helpers, one at a time", 1), ("helpers, two at a time", 2))
    for size in sizes:
        notes = {"short": 4, "long": 120}[size]
        for mode, parallel in modes + (("End session, one at a time", 1), ("End session, two at a time", 2)):
            rng = random.Random(7)                       # the same scripted durations for every schedule
            ending = mode.startswith("End")
            helper, main = Helper(), FakeProvider()
            helper.tags = ["Career"]
            helper.found = {"observations": observe(seen("I feel hopeful about the interview.", "Career"))}
            if live:
                sub_agent = main_agent = None
                ids = live
            else:
                sub_agent = Slow(helper, rng, END_SECONDS if ending else HELPER_SECONDS)
                main_agent = Slow(main, random.Random(11), MAIN_SECONDS)
                ids = (MAIN, SUB)
            agents.run_all = lambda calls, _limit=2, n=parallel: run_all(calls, n)
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                ctl = world(folder, notes, sub_agent, main_agent, *ids)
                if live:
                    ctl.adapter_factory = providers.adapter_for
                if ending:
                    ctl.set_pref("mental_record", "1")
                    ctl.set_pref("mental_helper", "1")
                times, failures = [], 0
                try:
                    for _ in range(runs):
                        try:
                            times.append(end_session(ctl) if ending else turn(ctl, mode, MESSAGE))
                        except RuntimeError:
                            failures += 1
                    stops = [] if live or ending else [cancel(ctl) for _ in range(5)]
                finally:
                    agents.run_all = limit
                    ctl.shutdown()
            factor = 1 if live else 1 / SCALE
            med, p95 = spread([t * factor for t in times]) if times else (None, None)
            row = {"history": size, "schedule": mode, "runs": len(times), "failures": failures, "median_s": med,
                   "p95_s": p95}
            if not live:
                n = len(times) or 1
                stopped = len(stops)
                row.update(sub_calls=len(sub_agent.sizes) / n, main_calls=(len(main_agent.sizes) - stopped) / n,
                           sub_chars=sum(sub_agent.sizes) // n, main_chars=main_agent.sizes[0] if main_agent.sizes else 0,
                           most_at_once=max(sub_agent.most, main_agent.most),
                           stop_ms=round(1000 * max(stops)) if stops else None)
            rows.append(row)
            print("  ".join(f"{k}={v:.1f}" if isinstance(v, float) else f"{k}={v}" for k, v in row.items()), flush=True)
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", type=int, default=12)
    ap.add_argument("--history", choices=("short", "long"), help="only this one (two halves can run side by side)")
    ap.add_argument("--json", help="also write the rows to this file")
    ap.add_argument("--live", action="store_true", help="send the synthetic messages to the real providers")
    ap.add_argument("--main", default="")
    ap.add_argument("--sub", default="")
    args = ap.parse_args()
    if args.live and not (providers.spec(args.main) and providers.spec(args.sub)):
        ap.error("--live needs --main and --sub, each one of: " + ", ".join(s.id for s in providers.SPECS))
    if not args.live:
        print("Scripted agents: durations are made up; compare the schedules only.")
    rows = measure(args.runs, (args.main, args.sub) if args.live else None,
                   (args.history,) if args.history else ("short", "long"))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=1)


if __name__ == "__main__":
    main()
