"""Follows what a user said in one chat until it is used in a later one, and back out again. No model is asked.

    .venv\\Scripts\\python -m evaluations.personal_model.lifecycle [B02 B03 B04]

The answers come from a recorded run (`recorded/`) or from the caller. Every step looks at what the app really did: the checks, the
database, the index of the local search and the exact request the main agent would get. Whether that agent would then
answer well is not measured and not claimed.
"""
import json
import os
import sys
import tempfile

from app import providers, session_commit
from app.domain import Feeling
from evaluations.personal_model import clock, corpus_v2, harness
from evaluations.personal_model.contracts import SETUP
from evaluations.personal_model.replayed import Client, Recorded
from evaluations.personal_model.stages import entry_id

RECORDED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recorded", "report6.json")
STEPS = ("stated", "recorded answer", "references", "other checks", "accepted", "events", "committed", "indexed", "retrieved", "in the request",
         "repeat changes nothing", "undone")


def recorded(path=RECORDED):
    with open(path, encoding="utf-8") as f:
        return json.load(f)["cases"]


def follow(case, gold, person, calls, folder):
    """{step: (fine, what shows it)} for a case of two chats: something is told in the first and needed in the second."""
    told = [o for o in gold["sessions"][0]["observations"] if not o["optional"]]
    answer = next(c["output"] for c in calls if c["purpose"] == "observations")["observations"]
    clients = {s.id: Client(s.id, Recorded(calls)) for s in providers.SPECS}
    d, out = harness.Driver(folder, harness.Wire(case["id"], clients), SETUP), {}
    os.makedirs(folder, exist_ok=True)
    ctl = d.open()
    try:
        ids = harness.seed(ctl, person)

        def begin(n):
            ctl.new_session("saved")
            ctl.set_settings(feeling=Feeling(case["feeling"]))
            for k in case["contexts"]:
                ctl.select_context(ids[k])
            return [d.say(m) for m in case["sessions"][n]["turns"]]

        first, before = begin(0), set(d.snapshot()["observations"])
        sid, draft = ctl.current.id, {}
        messages = {t["turn_id"]: t["message"] for t in first}
        inner = session_commit.apply                         # the draft is what a repeated commit is made of
        session_commit.apply = lambda *a, **kw: (draft.update(args=a), inner(*a, **kw))[1]
        try:
            end = d.end([ids[k] for k in case["contexts"]])
        finally:
            session_commit.apply = inner
        checks, after = end["record"]["checks"]["observations"], d.snapshot()["observations"]
        new = {i: o for i, o in after.items() if i not in before}

        def cites(o, quote):
            return any(e["turn_id"] in messages and quote in messages[e["turn_id"]] and e["start_pos"] < messages[e["turn_id"]].index(quote) + len(quote)
                       and messages[e["turn_id"]].index(quote) < e["end_pos"] for e in o["evidence"])

        out["stated"] = all(o["quote"] in m for o in told for m in [case["sessions"][0]["turns"][o["turn"] - 1]]), f"{len(told)} statements"
        out["recorded answer"] = bool(answer), f"{len(answer)} observations, sections {[o['sections'] for o in answer]}"
        out["references"] = not checks["unresolved_references"] and not any("section" in k for k in checks["rejection_reasons"]), \
            f"{checks['normalized_references']} names or variants resolved"
        out["other checks"] = not checks["rejection_reasons"], json.dumps(checks["rejection_reasons"])
        out["accepted"] = checks["accepted"] == checks["received"] == len(answer), f"{checks['accepted']} of {checks['received']}"
        labels = {o["event"] for o in answer if o.get("event")}
        groups = {o["event"] for o in end["observations"] if o["event"]}
        out["events"] = all(o["event"] for o in end["observations"]) if len(answer) > len(labels) > 0 else True, \
            f"{len(answer)} notes of {len(labels)} events, {len(groups)} groups stored"
        out["committed"] = bool(new) and all(any(cites(o, x["quote"]) for o in new.values()) for x in told), f"{len(new)} entries"
        allowed = {ids[k] for k in case["contexts"]}
        out["committed"] = out["committed"][0] and all(set(o["context_ids"]) <= allowed for o in new.values()), out["committed"][1]
        out["indexed"] = set(new) <= set(d.indexed()), f"{len(set(new) & set(d.indexed()))} of {len(new)}"
        rows = lambda: {t: ctl.store.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in (  # noqa: E731
            "personal_observations", "personal_evidence", "personal_items", "session_commits", "mental_entries", "progress")}
        was = rows()
        session_commit.apply(*draft["args"])
        out["repeat changes nothing"] = rows() == was, f"{was['personal_observations']} entries"
        later = begin(1)
        ctl.end_session()
        ctl.close_without_summary(ctl.current.id)
        needed = {i for i, o in new.items() if any(cites(o, x["quote"]) for x in told if "@" + x["key"] in {k for t in gold["sessions"][1]["turns"] for k in t["sources"]})}
        sent = {r["id"] for t in later for r in t["ranking"] if r["sent"]}
        out["retrieved"] = bool(needed & sent), f"{len(needed & sent)} of {len(needed)} notes that hold it"
        here = {entry_id(r) for t in later for r in t["refs"]}
        text = "\n".join(t["request"] for t in later)
        out["in the request"] = bool(needed & here) and all(new[i]["text"] in text for i in needed & here), f"{len(needed & here)} with their full text"
        ctl.undo_commit(sid)
        left = d.snapshot()["observations"]
        out["undone"] = not set(new) & set(left) and before <= set(left) and not set(new) & set(d.indexed()), \
            f"{len(set(new) & set(left))} left; {len(set(new) & set(d.indexed()))} still indexed"
    finally:
        d.close()
    return {k: out[k] for k in STEPS}


def run(cid, calls=None):
    c = corpus_v2.load()
    case = c.cases[cid]
    with tempfile.TemporaryDirectory(prefix="lifecycle", ignore_cleanup_errors=True) as tmp, clock.pinned(c.clock, clock.OFFSET):
        return follow(case, c.oracle[cid], c.personas[case["persona"]], calls or recorded()[cid], os.path.join(tmp, "data"))


def main(argv=None):
    bad = 0
    for cid in (sys.argv[1:] if argv is None else argv) or ["B02", "B03", "B04"]:
        print(cid)
        for step, (fine, why) in run(cid).items():
            bad += not fine
            print(f"  {'yes' if fine else 'NO ':3} {step}: {why}")
    return int(bad > 0)


if __name__ == "__main__":
    sys.exit(main())
