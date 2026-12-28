"""Shared by the synthetic tools: a throwaway profile, scripted agents and waiting for background work. The scripted
agents come from the tests; nothing here reads the user's data or contacts anything."""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]


def settle(ctl, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        ctl.jobs.drain()
        if ctl.jobs.pending == 0:
            ctl.jobs.drain()
            return
        time.sleep(0.002)
    raise TimeoutError("background work did not finish")
