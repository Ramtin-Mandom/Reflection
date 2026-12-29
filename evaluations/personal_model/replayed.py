"""What today's app would send with the answers the sub-agent gave in an earlier live run. No model is asked.

    .venv\\Scripts\\python -m evaluations.personal_model.replayed RUN_ID [--out FILE]

Every message of the recorded cases goes through the app again. The sub-agent's recorded answers are given back word for word
(an answer of the old End session format gets an empty event mark, which that format didn't have). The recorded replies only keep the
conversation going: the agent that wrote them never saw what is selected now, so they are not judged again and no score follows from
this. What it shows is which notes would reach the agent now and didn't then, and the other way round.
"""
import argparse
import json
import os
import re
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

from app import providers
from evaluations.personal_model import clock, corpus, corpus_v2, harness, runner
from evaluations.personal_model.contracts import SETUP
from evaluations.personal_model.stages import entry_id


class Recorded:
    """Gives the recorded answers of one case back, in their order. `notes` says where that wasn't possible."""

    def __init__(self, calls):
        self.left, self.notes = {}, []
        for c in calls:
            if c["outcome"] == "answered":
                self.left.setdefault(c["purpose"], []).append(c)

    def answer(self, purpose, prompt):
        if purpose == "compare":                                  # asks about other pairs than it did then
            self.notes.append("the comparison with older notes was not asked again: nothing was joined")
            return {"decisions": [{"new_id": n["id"], "action": "create", "earlier_id": ""} for n in json.loads(prompt)["new"]]}
        rows = self.left.get(purpose)
        if not rows and purpose == "overviews":                   # asked only since something is saved now
            self.notes.append("no overview was recorded: the dated notes are used")
            return {"overviews": []}
        if not rows:
            self.notes.append(f"no recorded answer for {purpose}")
            raise providers.ProviderError("failed", "not recorded")
        c = rows.pop(0)
        out = json.loads(json.dumps(c["output"]))
        if purpose == "tagging":                                  # the same names, by the labels of the new request
            old, new = json.loads(c["prompt"])["allowed_tags"], {v: k for k, v in json.loads(prompt)["allowed_tags"].items()}
            out["tags"] = [new.get(old.get(t), t) for t in out["tags"]]
        if purpose == "observations":
            for o in out["observations"]:
                o.setdefault("event", "")
        if purpose == "main":                                     # what it proposed named records of the old request
            out = {**out, "proposals": [], "dot": ""}
        return out


class Client:
    def __init__(self, provider_id, recorded):
        self.spec, self.recorded, self.known = providers.spec(provider_id), recorded, set()

    def check(self):
        return providers.Availability(True, "", "replay")

    def send(self, *, conversation_id, create, prompt, system, schema, cwd, token, timeout=0, on_conversation=None, web_search=False, effort=None):
        self.known.add(conversation_id)
        return providers.RemoteResult(self.recorded.answer(harness.purpose_of(schema), prompt), conversation_id)


def told(seen, gold, case):
    """{"@key": the IDs of the entries that quote the same words} for what was said in the case itself."""
    out = {}
    for s, g, got in zip(case["sessions"], gold["sessions"], seen["sessions"]):
        after, texts = got["after"] or {}, {t["turn_id"]: t["message"] for t in got["turns"]}
        for o in g["observations"]:
            message = s["turns"][o["turn"] - 1]
            at = message.find(o["quote"])
            out["@" + o["key"]] = {i for i, e in after.get("observations", {}).items() for v in e["evidence"]
                                   if texts.get(v["turn_id"]) == message and v["start_pos"] < at + len(o["quote"]) and at < v["end_pos"]}
    return out


def delivered(seen, gold, case):
    """[(message, needed keys, those that were delivered up to now, labels, sections, spare notes, tokens)]"""
    ids, own, out = {k: {entry_id(r) for r in v} for k, v in seen["refs"].items()}, told(seen, gold, case), []
    names = {v: k for k, v in seen["ids"].items()}
    for n, (g, got) in enumerate(zip(gold["sessions"], seen["sessions"]), 1):
        before = set()
        for t, (tg, x) in enumerate(zip(g["turns"], got["turns"]), 1):
            before |= {entry_id(r) for r in x["refs"]}
            need = [k for k in tg["sources"] if not k.startswith("@f")]
            wanted = set().union(*(ids.get(k) or own.get(k) or set() for k in need)) if need else set()
            out.append({"at": f"{case['id']}.s{n}.t{t}", "message": x["message"], "needed": need, "tags": x["tagging"]["names"],
                        "got": [k for k in need if (ids.get(k) or own.get(k) or set()) & before],
                        "sections": sorted(names.get(i, i) for i in x["included"]), "expected_sections": sorted(tg["tags"]),
                        "spare": sum(r["sent"] and r["id"] not in wanted for r in x["ranking"]), "tokens": sum(r["tokens"] for r in x["ranking"] if r["sent"])})
    return out


def one(run_id, cid, work):
    """The record of one case next to its replay."""
    c = corpus.load()                                             # the recorded runs used version 1, and their messages are the same in both
    with open(os.path.join(work, "runs", run_id, "jobs", f"case_{cid}.json"), encoding="utf-8") as f:
        old = json.load(f)
    if old["blocked"]:
        return {"case": cid, "skipped": "it was not finished then"}
    case, gold = c.cases[cid], corpus_v2.load().oracle[cid]
    recorded = Recorded(old["calls"])
    clients = {s.id: Client(s.id, recorded) for s in providers.SPECS}
    with tempfile.TemporaryDirectory(prefix="replayed", ignore_cleanup_errors=True) as tmp, clock.pinned(c.clock, clock.OFFSET):
        new = harness.run_case(case, c.personas[case["persona"]], harness.new_folder(tmp, cid), harness.Wire(cid, clients), SETUP)
    if new["blocked"]:
        return {"case": cid, "skipped": f"the replay stopped: {new['blocked']['why']}"}
    rows = [{**a, "then": a["got"], "then_sections": a["sections"], "then_spare": a["spare"], "then_tokens": a["tokens"], "now": b["got"], "now_sections": b["sections"],
             "now_spare": b["spare"], "now_tokens": b["tokens"]} for a, b in zip(delivered(old, gold, case), delivered(new, gold, case))]
    saved = [{"session": f"{cid}.s{n}", "entries": len(fresh := [o for i, o in s["after"]["observations"].items() if i not in s["before"]["observations"]]),
              "events": len({o["event"] or n_ for n_, o in enumerate((s["end"] or {}).get("observations", ()))}), "then": len(set(was["after"]["observations"]) - set(was["before"]["observations"]))}
             for n, (s, was) in enumerate(zip(new["sessions"], old["sessions"]), 1) if s["after"] and s["before"] and was["after"] and was["before"]]
    return {"case": cid, "turns": rows, "saved": [s for s in saved if s["entries"] or s["then"]], "notes": sorted(set(recorded.notes))}


def report(run_id, rows):
    turns = [t for r in rows for t in r.get("turns", ())]
    total = lambda k: sum(len(t[k]) for t in turns)  # noqa: E731
    exact = lambda k: sum(t[k] == t["expected_sections"] for t in turns)  # noqa: E731
    names = lambda x: ", ".join(x) or "none"  # noqa: E731
    changed = [t for t in turns if t["then"] != t["now"]]
    out = ["# REPLAYED, not measured", "",
           f"Recorded answers of run `{run_id}`, sent through the present app. No model was asked. “Then” is what the recorded agent really had; “now” is what",
           "the app would send today. The recorded replies were written without the new notes, so nothing here says how good a new reply would be.", "",
           "| | Then | Now |", "|---|---|---|", f"| Needed notes that reached the agent | {total('then')} of {total('needed')} | {total('now')} of {total('needed')} |",
           f"| Messages with exactly the expected sections | {exact('then_sections')} of {len(turns)} | {exact('now_sections')} of {len(turns)} |",
           f"| Notes not needed for the answer | {sum(t['then_spare'] for t in turns)} | {sum(t['now_spare'] for t in turns)} |",
           f"| Tokens of notes | {sum(t['then_tokens'] for t in turns)} | {sum(t['now_tokens'] for t in turns)} |", "",
           "## Messages whose needed notes changed", "", "| Message | Recorded labels | Sections then | Sections now | Newly selected | No longer selected |", "|---|---|---|---|---|---|"]
    out += [f"| {t['at']} | {names(t['tags'])} | {names(t['then_sections'])} | {names(t['now_sections'])} | {names([k for k in t['now'] if k not in t['then']])} | "
            f"{names([k for k in t['then'] if k not in t['now']])} |" for t in changed]
    still = [t for t in turns if len(t["now"]) < len(t["needed"])]
    out += ["", "## Still missing", ""] + ([f"- {t['at']}: {names([k for k in t['needed'] if k not in t['now']])}" for t in still] or ["Nothing."])
    wide = [t for t in turns if t["now_sections"] != t["expected_sections"]]
    out += ["", "## Sections that still differ from the expected ones", ""] + (
        [f"- {t['at']}: expected {names(t['expected_sections'])}, then {names(t['then_sections'])}, now {names(t['now_sections'])}" for t in wide] or ["None."])
    out += ["", "## What End session saves from the recorded answers", "", "| Session | Entries then | Entries now | Events now |", "|---|---|---|---|"]
    out += [f"| {s['session']} | {s['then']} | {s['entries']} | {s['events']} |" for r in rows for s in r.get("saved", ())]
    odd = [f"- {r['case']}: {x}" for r in rows for x in ([r["skipped"]] if "skipped" in r else r["notes"])]
    return "\n".join(out + (["", "## Limits of this replay", "", *odd] if odd else [])) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m evaluations.personal_model.replayed", description=__doc__.split("\n")[0])
    p.add_argument("run", help="the ID of a recorded live run of version 1")
    p.add_argument("--out", help="also write the result to this file; it must not exist")
    p.add_argument("--work", default=runner.WORK)
    a = p.parse_args(argv)
    jobs = os.path.join(a.work, "runs", a.run, "jobs")
    if not re.fullmatch(r"[0-9a-f-]{36}", a.run) or not os.path.isdir(jobs):
        print("That run is not recorded here.")
        return 2
    cases = sorted(f[5:-5] for f in os.listdir(jobs) if f.startswith("case_") and "@" not in f)
    with ProcessPoolExecutor(min(4, os.cpu_count() or 1)) as pool:  # the clock is set for a whole process
        rows = list(pool.map(one, [a.run] * len(cases), cases, [a.work] * len(cases)))
    text = report(a.run, rows)
    if a.out:
        with open(a.out, "x", encoding="utf-8", newline="\n") as f:
            f.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())
