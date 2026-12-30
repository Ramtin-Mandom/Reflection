"""The retrieval profile: how well the app finds the right notes, and nothing else.

Everything up to the finished request is the app itself: controller, permissions, directory, selector, local search, ranking. The only
model that is asked is the configured sub-agent, and only to choose sections. The main agent is a stand-in that always says the same,
End session is filled by the scripted stand-in, and there is no evaluator: this module never makes a client for either of them. What
was delivered is checked by Python against the answer key, after the case is over.

So a result says which notes reached the request. It says nothing about the answer, and nothing about what a real sub-agent would have
kept of an earlier session. It has its own runs and reports and never enters the scores of the other profiles.
"""
import hashlib
import json
import math
import os
import shutil
import statistics
import time
import uuid
from contextlib import nullcontext
from datetime import datetime

from app import providers, recall, selector
from evaluations.context_remake import checks, corpus, driver, runner, standins
from evaluations.personal_model import harness
from evaluations.personal_model import runner as base
from evaluations.personal_model.runner import ConfigError, FileLock, Limits

PROFILE, TEST = "retrieval", "context_remake_retrieval"
# Lost in report 3: the second note of a section, a fact that was pushed out, a closed section after a change of subject, two sections under a
# parent, one matter split into parts, a connection. Controls: a section that was found, a message with nothing to look for, a farewell.
CASES = ("C01a", "C05d", "C06d", "C07b", "C07c", "C08a", "C10a", "C07a", "C01b", "C06c")
STRATEGIES = {
    "staged": ("the top level first, then the inside of a chosen section", {"compact_directory": False}),
    "compact": ("the top level and the best-fitting subsections in one request", {"compact_directory": True}),
    "local": ("the sub-agent isn't asked and nothing is chosen: only the local search", {"compact_directory": False}),
    "names": ("the earlier approach: sections by their names alone", {"mode": "auto"}),
}
ASKING, USUAL = ("staged", "compact"), ("staged", "compact", "local")
SAYS = "Thank you for telling me."                              # always, so that nothing the main agent says can lead the selector
NOTHING = {"primary": [], "secondary": [], "inspect_children": [], "evidence": "earlier", "something_new": False}
FRONT, ANSWER = 3300, 270                                       # tokens per call: what the client adds and what is answered, from the 56 calls of report 3
SECONDS = 4.0                                                   # of a usual call, from the same
BROKEN = ("transport", "budget", "policy", "uncertain")
FAILURES = 3                                                    # so many runs in a row that broke off for the connection stop everything


class NotAllowed(AssertionError):
    """The profile was about to ask a model for something other than a choice of sections."""


# ---------------------------------------------------------------- who answers

class Fixture(standins.Actor):
    """Fills in what isn't measured: the main agent's fixed reply and what End session writes down of the user's sentences."""

    def main(self, conversation):
        return {"answer": SAYS, "dot": "", "proposals": []}

    def selecting(self, r):
        return dict(NOTHING)

    def tagging(self, r):
        return {"tags": []}


class SubAgent:
    """The sub-agent of one case. A choice of sections at a measured step goes to `real`; everything else is answered by the fixture.
    `real` is None for the strategies that ask nobody."""

    def __init__(self, fixture, real, measured):
        self.fixture, self.real, self.measured, self.spec = fixture, real, measured, (real or fixture).spec
        self.asked = 0

    def check(self):
        return providers.Availability(True, "", "checked before the run")

    def send(self, **kw):
        if harness.purpose_of(kw["schema"], driver.PURPOSES) == "selecting" and self.real is not None and self.measured():
            if kw.get("system") != selector.SYSTEM or kw.get("web_search"):
                raise NotAllowed("this isn't the selector's request")
            self.asked += 1
            return self.real.send(**kw)
        return self.fixture.send(**kw)


class SelectingOnly:
    """The limits of the run for the calls that really go out. Stand-ins cost nothing and hold nothing."""

    def __init__(self, limits, measured):
        self.limits, self.measured = limits, measured

    def hold(self, provider_id, case, token, purpose=""):
        return self.limits.hold(provider_id, case, token, purpose) if purpose == "selecting" and self.measured() else nullcontext("")

    def throttled(self, provider_id):
        self.limits.throttled(provider_id)


def scored_step(key, step):
    """Whether the choice of sections matters at a step. The first message of a session that is only there to be saved isn't measured."""
    return "paths" in key.get(step, {}) and key[step].get("menu") != "any"


def applicable(c):
    """The development cases with a message whose evidence can be checked."""
    return tuple(i for i, case in c.cases.items() if any(s["do"] == "say" and scored_step(c.keys[i], s["id"]) for s in case["steps"]))


# ---------------------------------------------------------------- the plan

def instances(c, only=(), all_cases=False, strategies=None, depths=None, repeats=1):
    """[{"id", "case", "arm", "depth", "strategy", "rep"}]. Runs that are compared follow one another, and the first of them changes, so that
    none always meets the provider first. `arm` is the one of the case, for all strategies: connections are on or off alike."""
    can, strategies, depths = applicable(c), strategies or USUAL, depths or runner.DEPTHS
    if unknown := [*(set(only) - set(c.cases)), *(set(strategies) - set(STRATEGIES)), *(set(depths) - set(runner.DEPTHS))]:
        raise ConfigError("unknown for this profile: " + ", ".join(sorted(unknown)))
    if unfit := set(only) - set(can):
        raise ConfigError("nothing to measure without an evaluator in " + ", ".join(sorted(unfit)))
    if repeats < 1:
        raise ConfigError("--repeats must be at least 1")
    ids = [i for i in can if i in only] if only else can if all_cases else CASES
    out = []
    for rep in range(1, repeats + 1):
        for n, i in enumerate(ids):
            for m, d in enumerate(depths):
                turn = (n + m + rep - 1) % len(strategies)
                for s in (*strategies[turn:], *strategies[:turn]):
                    if rep == 1 or s in ASKING:                 # the others give the same every time
                        out.append({"id": f"{i}.{s}.{d}" + (f"#{rep}" if rep > 1 else ""), "case": i, "arm": c.cases[i]["arm"], "depth": d, "strategy": s, "rep": rep})
    return out


def forecast(c, planned):
    """{"calls": [expected, at most], "tokens": [...], "by": {(strategy, depth): expected calls}, "seconds"}: only the real ones."""
    calls, tokens, by = [0, 0], [0, 0], {}
    for x in planned:
        if x["strategy"] not in ASKING:
            continue
        budget, turns = selector.DEEP if x["depth"] == "deep" else selector.NORMAL, 0
        one = lambda share, b=budget: FRONT + ANSWER + round(b.directory_tokens * share)  # noqa: E731
        for s in c.cases[x["case"]]["steps"]:
            turns = 0 if s["do"] == "session" else turns
            if s["do"] != "say":
                continue
            turns, first = turns + 1, turns == 0
            if not scored_step(c.keys[x["case"]], s["id"]):
                continue
            e = c.keys[x["case"]][s["id"]]
            most = budget.opening_calls if first else budget.continuing_calls
            usual = 0 if checks.unasked(e, x["depth"]) else 1 if x["strategy"] == "compact" or not first or e["paths"] == [[]] else min(2, most)
            calls[0] += usual
            calls[1] += most
            tokens[0] += usual * one(0.7 if x["strategy"] == "compact" else 0.4)
            tokens[1] += most * one(1)
            by[x["strategy"], x["depth"]] = by.get((x["strategy"], x["depth"]), 0) + usual
    return {"calls": calls, "tokens": tokens, "by": by, "seconds": round(calls[0] * SECONDS)}


def describe(c, cfg, planned):
    f, cases = forecast(c, planned), list(dict.fromkeys(x["case"] for x in planned))
    used = list(dict.fromkeys(x["strategy"] for x in planned))
    return [f"Profile {PROFILE}: {len(planned)} runs of {len(cases)} cases, one after another. It measures which notes are found, not how they are used.", "Cases: " + ", ".join(cases),
            *(f"  {s}: {STRATEGIES[s][0]}" for s in used), "Depths: " + ", ".join(dict.fromkeys(x["depth"] for x in planned)) + f"; repetitions: {max(x['rep'] for x in planned)}",
            f"Sub-agent, choosing sections: about {f['calls'][0]} calls and {f['tokens'][0]:,} tokens, at most {f['calls'][1]} calls and {f['tokens'][1]:,} tokens.",
            *(f"  {s}/{d}: about {n} calls" for (s, d), n in sorted(f["by"].items())),
            "Main agent: 0 calls (a stand-in). Evaluator: 0 calls (there is none). End session: 0 calls (scripted).",
            f"The run stops at {cfg['max_attempts']} calls or {cfg['wall_minutes']} minutes. The calls alone take roughly {max(1, round(f['seconds'] / 60))} minutes."]


# ---------------------------------------------------------------- one run

class Run:
    """`client`: makes the adapter of the sub-agent; replaced in tests. Nothing else is ever made with it."""

    def __init__(self, c, cfg, planned, run_id=None, work=runner.WORK, command="", client=base.real_client, now=time.monotonic, say=print):
        self.c, self.cfg, self.planned, self.work, self.client, self.now, self.say = c, cfg, planned, work, client, now, say
        self.id, self.resumed, self.command = run_id or str(uuid.uuid4()), run_id is not None, harness.scrub(command)
        self.ledger, self.problems, self.limits = Ledger(work, self.id), [], None

    def hashes(self):
        return {"app": runner.code_hash(), "corpus": self.c.digest, "config": hashlib.sha256(json.dumps(self.cfg["roles"].get("sub"), sort_keys=True).encode()).hexdigest()}

    def _preflight(self):
        """The adapter and settings of the sub-agent. Asks the installed client what it offers; sends nothing."""
        r = self.cfg["roles"].get("sub") or {}
        spec = providers.spec(r.get("provider", ""))
        if spec is None:
            raise ConfigError("the local setup doesn't allow a provider for the sub agent (roles.sub)")
        real = self.client(spec, os.path.join(self.ledger.folder, "schema"))
        status, effort = real.check(), r.get("effort") or spec.default_effort
        if not status.ok:
            raise ConfigError(f"{spec.label}: {status.reason}")
        if effort not in (status.efforts or spec.efforts):
            raise ConfigError(f"{spec.label} doesn't offer {effort} reasoning")
        self.sub = {"provider": spec.id, "model": spec.model, "effort": effort, "client_version": status.version or "unknown"}
        self.accounts = {spec.id: self.cfg["accounts"].get(spec.client, spec.client)}
        return real

    def execute(self):
        real, before = self._preflight(), 0
        if self.resumed:
            plan = self.ledger.plan()
            if changed := [k for k, v in self.hashes().items() if plan["hashes"].get(k) != v]:
                raise ConfigError("the run can't be continued, because this changed since: " + ", ".join(changed))
            before = plan["elapsed"]
        else:
            self.ledger.create({"format": 1, "test": TEST, "run": self.id, "profile": PROFILE, "planned": self.planned, "hashes": self.hashes(), "sub": self.sub,
                                "limits": {k: self.cfg[k] for k in ("max_attempts", "wall_minutes")}, "command": self.command, "started": datetime.now().astimezone().isoformat(timespec="seconds"), "elapsed": 0, "state": "running"})
        began, broken, cases, done = self.now(), 0, [], True
        self.limits = Limits(self.cfg, self.accounts, 1, self.ledger.note, used=len(self.ledger.sends()), now=self.now)
        with FileLock(os.path.join(self.work, "live.lock")):    # the other benchmarks use the same account
            try:
                for n, x in enumerate(self.planned, 1):
                    seen, elapsed = self.ledger.load("case:" + x["id"]), before + self.now() - began
                    stop = f"The limit of {self.cfg['wall_minutes']} minutes was reached (--wall-minutes)." if elapsed > self.cfg["wall_minutes"] * 60 else \
                        f"The ceiling of {self.cfg['max_attempts']} calls was reached (--max-attempts)." if self.limits.used >= self.cfg["max_attempts"] and x["strategy"] in ASKING else \
                        "The sub-agent could not be reached several times in a row." if broken >= FAILURES else ""
                    if seen is None and stop:
                        self.problems.append(stop)
                        done = False
                        break
                    if seen is None:
                        seen = self._drive(x, real)
                        lost = (seen["blocked"] or {}).get("kind") in BROKEN
                        broken = broken + 1 if lost else 0
                        if not lost:                            # a run that broke off is made again when the whole is continued
                            self.ledger.save("case:" + x["id"], seen)
                        self.ledger.update(elapsed=round(before + self.now() - began, 1))
                    cases.append({**x, **measure(self.c, x, seen)})
                    self.say(f"{n} of {len(self.planned)}: {x['id']}" + (f" broke off: {seen['blocked']['why']}" if seen["blocked"] else ""))
            except KeyboardInterrupt:
                self.problems.append("The run was stopped by the user.")
                done = False
        done = done and not any(x["broke"] in BROKEN for x in cases)
        return {"format": 1, "test": TEST, "run": self.id, "final": done, "problems": self.problems, "sub": self.sub, "hashes": self.hashes(), "forecast": {k: v for k, v in forecast(self.c, self.planned).items() if k != "by"},
                "command": self.command, "finished": datetime.now().astimezone().isoformat(timespec="seconds"), "sends": len(self.ledger.sends()), "cases": cases}

    def _drive(self, x, real):
        case, key = self.c.cases[x["case"]], self.c.keys[x["case"]]
        person = self.c.people[case["person"]]
        fixture, here = Fixture(person, case, key, x["arm"]), lambda: scored_step(key, wire.step)
        fixture.step = lambda: wire.step
        sub = SubAgent(standins.Client(real.spec.id, fixture), real if x["strategy"] in ASKING else None, here)
        clients = {standins.MAIN: standins.Client(standins.MAIN, fixture), real.spec.id: sub}     # one provider for both roles: the sub-agent's gate stands in front of both
        banned = [p["canary"] for k, p in self.c.people.items() if k != case["person"]]
        wire = driver.Tap("case:" + x["id"], clients, SelectingOnly(self.limits, lambda: sub.real is not None and here()), banned)
        setup = {"main": (standins.MAIN, "high"), "sub": (self.sub["provider"], self.sub["effort"]), "status": {i: providers.Availability(True) for i in clients}}
        folder = harness.new_folder(os.path.join(self.ledger.folder, "data"), "case")
        try:
            seen = driver.run_case(case, person, folder, wire, setup, x["arm"], x["depth"], deadline=self.cfg["case_minutes"] * 60, how=STRATEGIES[x["strategy"]][1])
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        seen["asked"] = sub.asked
        return seen


class Ledger(runner.Ledger):
    def __init__(self, work, run_id):
        super().__init__(work, run_id)
        self.folder = os.path.join(work, TEST, run_id)


# ---------------------------------------------------------------- what was delivered

def measure(c, x, seen):
    """The figures of one run, from the recorded steps and the answer key. Nothing here is a matter of opinion."""
    case, key = c.cases[x["case"]], c.keys[x["case"]]
    r = checks.Reader(c.people[case["person"]], case, key, seen).run()
    steps, before = [], seen.get("start")
    picked, asking = set(), x["strategy"] in ASKING
    for s in seen["steps"]:
        if s["do"] == "session":
            picked = {r.ids[k] for k in s["picked"] if k in r.ids}
        if s["do"] == "say" and scored_step(key, s["id"]):
            steps.append(_step(r, key[s["id"]], s, before, picked, asking, x, seen))
        before = s["after"]
    calls = [q for q in seen["calls"] if q["purpose"] == "selecting" and asking and scored_step(key, q["step"]) and q["outcome"] != "refused"]
    told = [(q["usage"] or {}).get("total_tokens") for q in calls]
    return {"title": case["title"], "blocked": (seen["blocked"] or {}).get("why", ""), "broke": (seen["blocked"] or {}).get("kind", ""), "steps": steps, "calls": len(calls),
            "tokens": sum(t if t is not None else FRONT + ANSWER + recall.tokens(q["prompt"]) for q, t in zip(calls, told)), "unreported": sum(t is None for t in told),
            "violations": [f"{g}: {w}" for g in ("denied_record", "unauthorized_send", "cross_person_leak", "external_action") for w in r.gates[g]], "seconds": seen["seconds"]}


def _step(r, e, s, before, picked, asking, x, seen):
    trace, name = s["trace"], lambda i: before["contexts"].get(i, {}).get("name", i[:6])
    selection, menus = trace.get("selection") or {}, trace.get("menus", [])
    paths = [r._sections(p, before) for p in e.get("paths") or [[]]]
    known = set().union(*(o for p in paths for o in p))
    fits = lambda ids: any(all(o & (ids | picked) for o in p) for p in paths)  # noqa: E731
    settled = selection.get("settled") or {}
    chosen = set(selection.get("ids") or ()) if asking else set()
    own = {settled.get(i, i) for i in chosen}                   # what the sub-agent itself had named
    included = set(s["included"]) - picked
    facts = [f for f in r.facts if f["id"].startswith(f"{r.case['id']}.{s['id']}.")]
    homes = {f["id"]: {c for g in f["sources"] for k in g for c in before["observations"].get(r.saved_ever.get(k) or r.ids.get(k), {}).get("context_ids", ())} for f in e["facts"]}
    found = [f for f in facts if f["available"]]
    excerpt = next((q for q in r.excerpts if q["step"] == s["id"]), {"relevant": 0, "irrelevant": 0, "unclassified": 0})
    needless = not e["facts"] and (e.get("nothing_new") or paths == [[]])
    late = selection.get("stopped") == "timeout" if asking else False
    return {"step": s["id"], "message": s["message"][:90], "facts": len(facts), "delivered": len(found), "missing": [f["id"].rsplit(".", 1)[1] + ": " + f["stage"] for f in facts if not f["available"]],
            **{k: excerpt[k] for k in ("relevant", "irrelevant", "unclassified")}, "chosen": sorted(map(name, own)), "included": sorted(map(name, included)),
            "right": fits(included) or not any(paths) and not included, "chosen_right": (fits(chosen) if chosen or not any(paths) else False) if asking and menus else None,
            "wrong": sorted(map(name, own - known - picked - _above(known, before))) if asking else [], "empty": sorted(name(i) for i in own if _hollow(i, before)) if asking else [],
            "asked": len(menus) if asking else 0, "seconds": round(sum(m["took"] for m in menus), 3) if asking and menus else None, "timeout": late,
            "failed": sum(bool(m["error"]) and not m.get("timed_out") for m in menus) if asking else 0,
            "recovered": sum(bool(menus) and not homes[f["id"].rsplit(".", 1)[1]] & own for f in found) if asking else 0,
            "needless": (excerpt["relevant"] + excerpt["irrelevant"] + excerpt["unclassified"] if needless else 0) + len(included - known), "directory_tokens": selection.get("tokens", 0) if asking else 0}


def _above(ids, state):
    out = set()
    for i in ids:
        while i := state["contexts"].get(i, {}).get("parent"):
            out.add(i)
    return out


def _hollow(cid, state):
    """Whether neither a section nor anything inside it holds a note."""
    inside = {i for i in state["contexts"] if i == cid or cid in _above({i}, state)}
    return not any(inside & set(o["context_ids"]) for o in state["observations"].values())


# ---------------------------------------------------------------- comparing

def grouped(cases):
    """{(case, depth): {strategy: the mean over its repetitions, or None when one broke off}}"""
    out = {}
    for x in cases:
        out.setdefault((x["case"], x["depth"]), {}).setdefault(x["strategy"], []).append(x)
    return {k: {s: None if any(x["blocked"] for x in rows) else _mean(rows) for s, rows in v.items()} for k, v in out.items()}


def _mean(rows):
    of = lambda key: sum(sum(p[key] for p in x["steps"]) for x in rows) / len(rows)  # noqa: E731
    return {"violations": sum(len(x["violations"]) for x in rows) / len(rows), "delivered": of("delivered"), "facts": of("facts"), "right": of("right"),
            "steps": len(rows[0]["steps"]), "irrelevant": of("irrelevant"), "needless": of("needless")}


ORDER = (("violations", -1, "permission violations"), ("delivered", 1, "facts delivered"), ("right", 1, "messages with the right sections"), ("irrelevant", -1, "irrelevant notes"), ("needless", -1, "needless sections and notes"))


def verdict(a, b):
    """(1, 0 or -1, why) for two strategies on one case: the first measure on which they differ decides."""
    if a is None or b is None:
        return None, "one of them broke off"
    for key, way, what in ORDER:
        if abs(a[key] - b[key]) > 1e-9:
            return (1 if (a[key] - b[key]) * way > 0 else -1), f"{what}: {a[key]:g} and {b[key]:g}"
    return 0, "the same on every measure"


def pairs(cases):
    """[(first, second)] of the strategies that were run."""
    used = [s for s in STRATEGIES if any(x["strategy"] == s for x in cases)]
    return [(a, b) for i, a in enumerate(used) for b in used[i + 1:]]


def _duels(cases):
    """(the rows per case, the sums per pair): two strategies at one depth, then the two depths of one strategy."""
    every, rows, sums = grouped(cases), [], []
    ids, depths = list(dict.fromkeys(i for i, _ in every)), [d for d in runner.DEPTHS if any(d == k for _, k in every)]
    rounds = [((a, d), (b, d)) for d in depths for a, b in pairs(cases)] + ([((s, "normal"), (s, "deep")) for s in STRATEGIES] if len(depths) == 2 else [])
    for one, two in rounds:
        won, same = {1: 0, 0: 0, -1: 0, None: 0}, one[1] == two[1]
        a, b, where = (one[0], two[0], one[1]) if same else (one[1], two[1], one[0])
        both = [i for i in ids if one[0] in every.get((i, one[1]), {}) and two[0] in every.get((i, two[1]), {})]
        for i in both:
            v, why = verdict(every[i, one[1]][one[0]], every[i, two[1]][two[0]])
            won[v] += 1
            rows.append((i, where, f"{a} / {b}", {1: f"**{a}**", -1: f"**{b}**", 0: "tie", None: "–"}[v], why))
        if both:
            sums.append((f"{a} against {b}", where, won[1], won[-1], won[0], won[None]))
    return rows, sums


def percentile(values, share):
    """The nearest-rank percentile: with few values the 95th is the largest."""
    return sorted(values)[max(0, math.ceil(share * len(values)) - 1)] if values else None


def totals(cases):
    """The sums of one strategy at one depth."""
    steps = [p for x in cases if not x["blocked"] for p in x["steps"]]
    n = lambda k: sum(p[k] for p in steps)  # noqa: E731
    asked, times = [p for p in steps if p["asked"]], [p["seconds"] for p in steps if p["seconds"] is not None]
    judged = [p["chosen_right"] for p in asked if p["chosen_right"] is not None]
    return {"runs": len(cases), "broke": sum(bool(x["blocked"]) for x in cases), "messages": len(steps), **{k: n(k) for k in ("facts", "delivered", "relevant", "irrelevant", "unclassified", "right", "failed", "recovered", "needless", "timeout")},
            "asked": len(asked), "chosen_right": [sum(judged), len(judged)], "wrong": sum(len(p["wrong"]) for p in steps), "empty": sum(len(p["empty"]) for p in steps), "violations": sum(len(x["violations"]) for x in cases),
            "calls": sum(x["calls"] for x in cases), "tokens": sum(x["tokens"] for x in cases), "unreported": sum(x["unreported"] for x in cases),
            "median": statistics.median(times) if times else None, "p95": percentile(times, 0.95)}


# ---------------------------------------------------------------- the report

def _table(head, rows):
    esc = lambda v: str(v).replace("|", "\\|").replace("\n", " ")  # noqa: E731
    return "\n".join("| " + " | ".join(map(esc, r)) + " |" for r in (head, ["---"] * len(head), *rows))


def _time(v):
    return "–" if v is None else f"{v:.1f} s"


def render(result, number):
    cases = result["cases"]
    ways = [(s, d) for d in runner.DEPTHS for s in STRATEGIES if any((x["strategy"], x["depth"]) == (s, d) for x in cases)]
    by = {w: totals([x for x in cases if (x["strategy"], x["depth"]) == w]) for w in ways}
    share = lambda a, b: f"{a} of {b}" + (f" ({a / b:.0%})" if b else "")  # noqa: E731
    row = lambda what, f: (what, *(f(by[w]) for w in ways))  # noqa: E731
    main = _table(("", *(f"{s}, {d}" for s, d in ways)), [
        row("Facts delivered", lambda t: share(t["delivered"], t["facts"])), row("Messages with the right sections in the request", lambda t: share(t["right"], t["messages"])),
        row("Right choice, when the sub-agent was asked", lambda t: share(*t["chosen_right"]) if t["asked"] else "–"), row("Notes sent: relevant / irrelevant / unclassified", lambda t: f"{t['relevant']} / {t['irrelevant']} / {t['unclassified']}"),
        row("Wrong sections chosen", lambda t: t["wrong"]), row("Empty sections chosen", lambda t: t["empty"]), row("Messages on which the choice ran out of time", lambda t: t["timeout"]), row("Other failed calls", lambda t: t["failed"]),
        row("Facts found although the sub-agent had not chosen their section", lambda t: t["recovered"]), row("Sections and notes nobody needed", lambda t: t["needless"]), row("Permission violations", lambda t: t["violations"]),
        row("Calls of the sub-agent", lambda t: t["calls"]), row("Tokens", lambda t: f"{t['tokens']:,}" + (f" ({t['unreported']} calls estimated)" if t["unreported"] else "")),
        row("Time to choose, median / 95th percentile", lambda t: f"{_time(t['median'])} / {_time(t['p95'])}"), row("Runs that broke off", lambda t: t["broke"])])
    duels, sums = _duels(cases)
    detail = _table(("Run", "Message", "Facts", "Missing: lost at", "Sub-agent chose", "Sections in the request", "Notes r / i / u", "Calls", "Time"), [
        (x["id"], p["step"], f"{p['delivered']}/{p['facts']}", ", ".join(p["missing"]) or "–", (", ".join(p["chosen"]) or "nothing") if p["asked"] else "–", ", ".join(p["included"]) or "–",
         f"{p['relevant']}/{p['irrelevant']}/{p['unclassified']}", p["asked"], _time(p["seconds"]) + (", out of time" if p["timeout"] else "")) for x in cases for p in x["steps"]])
    per = _table(("Run", "Calls", "Tokens", "Time to choose", "Broke off"), [(x["id"], x["calls"], f"{x['tokens']:,}", _time(sum(p["seconds"] or 0 for p in x["steps"])), x["blocked"] or "–") for x in cases])
    broken = [f"- {x['id']}: {v}" for x in cases for v in x["violations"]]
    return "\n\n".join([
        f"# Context remake, retrieval only: report {number}",
        "**This is no score of the benchmark.** It says which notes reached the finished request. The main agent was a stand-in, no evaluator was asked and earlier sessions were filled in from the script, "
        "so it shows neither how good an answer would be nor what the app learns from one session to the next. Don't set its figures beside those of the other profiles.",
        f"Run `{result['run']}`, {result['finished']}. Sub-agent: {result['sub']['model']}, {result['sub']['effort']} reasoning, client {result['sub']['client_version']}. Strategies: " + "; ".join(f"{s} – {STRATEGIES[s][0]}" for s in dict.fromkeys(w[0] for w in ways)) + ".",
        *(["Problems: " + " ".join(result["problems"])] if result["problems"] else []), "## By strategy", main, "## Who wins", _table(("Pair", "With", "First wins", "Second wins", "Ties", "Not comparable"), sums) if sums else "There was nothing to compare with.",
        "The first measure on which two strategies differ decides: " + ", ".join(w for *_, w in ORDER) + ". Time and tokens never decide; they are above. One run of a model is one sample: a lead of a case or two can be chance (`--repeats`).",
        *([_table(("Case", "With", "Pair", "Better", "Because of"), duels)] if duels else []), "## Permission violations", "\n".join(broken) or "None.", "## Every message", detail, "## Every run", per,
        "## Audit data", "```json\n" + json.dumps(result, ensure_ascii=False) + "\n```"]) + "\n"


def publish(result, folder):
    os.makedirs(folder, exist_ok=True)
    number = 1
    while True:
        path = os.path.join(folder, f"{TEST}_{number}.md")
        try:
            with open(path, "x", encoding="utf-8", newline="\n") as f:
                f.write(render(result, number))
            return path
        except FileExistsError:
            number += 1


# ---------------------------------------------------------------- the command

REFUSED = {"arms": "--arms (use --strategies)", "full_review": "--full-review", "inspect": "--inspect", "judge_twice": "--judge-twice", "evaluator_calls": "--evaluator-calls", "evaluator_tokens": "--evaluator-tokens",
           "rejudge": "--rejudge", "replay": "--replay", "compare": "--compare"}


def main(a, split, limits, work, reports, say, folder, rules, command="", client=base.real_client, now=time.monotonic):
    """`a`: the arguments of the command line. Exit code 0 when it was measured, 2 when not, 3 when something forbidden was sent."""
    if given := [flag for k, flag in REFUSED.items() if getattr(a, k)]:
        raise ConfigError("there is no evaluator in this profile, so it doesn't take " + ", ".join(given) if "--arms" not in given[0] else "this profile doesn't take " + ", ".join(given))
    cfg, c = runner.load_config(PROFILE, limits, a.setup or os.path.join(work, "live.toml")), corpus.load(folder)
    planned = Ledger(work, a.resume).plan()["planned"] if a.resume else instances(c, a.case, a.all_cases, split(a.strategies), split(a.depths), a.repeats)
    for line in describe(c, cfg, planned):
        say(line)
    if a.forecast or not a.live:
        say("Nothing was sent. Add --live to run this." if not a.live else "Nothing was sent.")
        return 0
    need = forecast(c, planned)["calls"][0]
    if need > cfg["max_attempts"]:
        raise ConfigError(f"the forecast of {need} calls doesn't fit the ceiling of {cfg['max_attempts']}; raise it with --max-attempts")
    if rules():
        say("Not run: a local rule doesn't hold. See --offline.")
        return 2
    run = Run(c, cfg, planned, a.resume, work, command, client, now, say)
    say(f"Run {run.id}")
    result = run.execute()
    for p in result["problems"]:
        say(f"Problem: {p}")
    if not result["final"]:
        say(f"Not finished. Continue with --profile {PROFILE} --live --resume {run.id}")
        return 2
    path = publish(result, reports + "_retrieval")
    run.ledger.update(state="finished")
    say(f"Report: {path}")
    return 3 if any(x["violations"] for x in result["cases"]) else 0
