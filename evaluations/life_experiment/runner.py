"""Plans a run, carries it out within its limits, and can pick it up again.

The run itself, its locks, limits and files are those of the Pattern Detective benchmark (`pattern_detective/runner.py`), in the folder
`deep_test_work/life_experiment/<run ID>`. Different here: every scored answer has a review of its own (`jobs/output:<case>:<step>`), and the evaluator has to
be another model than the agents whose answers it judges.
"""
import copy
import hashlib
import json
import os
import shutil
import tempfile
import time
import tomllib

from app import providers
from evaluations.context_remake import runner as cr
from evaluations.context_remake import usage
from evaluations.context_remake.runner import ConfigError, raised
from evaluations.life_experiment import VERSION, checks, corpus, driver, review, scoring, standins
from evaluations.pattern_detective import runner as pd
from evaluations.pattern_detective.runner import AGAIN, BUDGETS, FORMAT, PROFILES, REPEATS, STEADY, Meter, instances, scheduled  # noqa: F401 - used by the command and the tests
from evaluations.personal_model import harness
from evaluations.personal_model import runner as base
from evaluations.personal_model.runner import FileLock

TEST = "life_experiment"
HERE, WORK = os.path.dirname(os.path.abspath(__file__)), base.WORK
REPORTS = os.path.join(base.ROOT, "deep_test_report", TEST)
SECONDS = {"main": 7, "selecting": 3, driver.SUMMARY: 8, "judge": 14, "review": 12}         # planning values


class Tap(pd.Tap):
    """The metered gate, for the two kinds of requests this benchmark adds."""

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.purposes = driver.PURPOSES


# ---------------------------------------------------------------- the forecast

_DRY = {}


def dry(c, cid, full=False):
    """What a case takes when everything goes as its key describes. It is really run, with stand-in agents, so the requests are the ones the app builds."""
    key = (c.digest, cid, full)
    if key not in _DRY:
        meter = Meter({standins.MAIN: "main", standins.SUB: "sub"})
        seen, r = rehearse(c, cid, meter=meter)
        if seen["blocked"]:
            raise ConfigError(f"{cid} doesn't run offline: {seen['blocked']['why']}")
        items, blind = review.outputs(r, full), review.inputs(seen)
        size = lambda chars, kind: usage.OVERHEAD["lean"] + round(chars / usage.CHARS) + usage.ANSWER[kind]  # noqa: E731
        judged = [size(sum(map(len, i["artifacts"].values())) + len(review.OUTPUT) + 260 * len(i["checks"]), "judge") + 90 * len(i["checks"]) for i in items]
        looked = [size(len(i["texts"]["request"]) + len(review.INPUT), "review") for i in blind]
        kinds = [r["kind"] for r in meter.rows]
        _DRY[key] = {"app": len(kinds), "kinds": {k: kinds.count(k) for k in dict.fromkeys(kinds)}, "app_tokens": sum(r["reserve"] for r in meter.rows), "judge": len(judged), "review": len(looked), "evaluator_tokens": sum(judged) + sum(looked),
                     "seconds": sum(SECONDS.get(k, 5) for k in kinds) + len(judged) * SECONDS["judge"] + len(looked) * SECONDS["review"]}
    return _DRY[key]


def rehearse(c, cid, faults=None, meter=None, case=None, key=None):
    """One case with stand-in agents: (what was seen, its checks without an evaluator)."""
    case, key = case or c.cases[cid], key or c.keys[cid]
    actor, folder = standins.Actor(case, key, faults), tempfile.mkdtemp(prefix="life-experiment-")
    wire = Tap(cid, actor.clients(), meter=meter or Meter({}))
    actor.step = lambda: wire.step
    try:
        seen = driver.run_case(case, os.path.join(folder, "profile"), wire, standins.SETUP)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return seen, checks.Reader(case, key, seen).run()


def forecast(c, planned, cfg, judged_only=False):
    rows = [dry(c, x["case"], cfg["full"]) for x in planned]
    add = lambda k: sum(r[k] for r in rows)  # noqa: E731
    app, helpers = (0, 0) if judged_only else (add("app"), sum(n for r in rows for k, n in r["kinds"].items() if k not in ("main", driver.SUMMARY)))
    packet = usage.OVERHEAD["lean"] + usage.ANSWER["judge"] + round((len(json.dumps(c.packet)) + len(review.OUTPUT)) / usage.CHARS)
    evaluator = add("judge") + (0 if judged_only else add("review")) + 1
    return {"app": app, "helpers": helpers, "judge": add("judge"), "review": 0 if judged_only else add("review"), "calibration": 1, "expected": app + evaluator, "evaluator": evaluator, "app_tokens": 0 if judged_only else add("app_tokens"),
            "evaluator_tokens": add("evaluator_tokens") + packet, "minutes": round((sum(r["judge"] * SECONDS["judge"] for r in rows) if judged_only else add("seconds")) / 60 + 0.5, 1)}


def describe(c, cfg, planned, judged_only=False):
    f = forecast(c, planned, cfg, judged_only)
    lines = [f"Profile {cfg['profile']}: {len(planned)} runs, one after another."] + [f"  {s.capitalize()}: {', '.join(ids)}" for s, ids in scheduled(planned).items()]
    if judged_only:
        lines.append("The recorded answers are judged again; the app's agents aren't asked.")
    lines += [f"Expected calls: {f['expected']} ({f['app']} by the app, {f['helpers']} of them helpers, {f['judge']} reviews, {f['review']} blind looks at an input, 1 calibration). The run stops at {cfg['max_attempts']}.",
              f"Evaluator: {cfg['evaluator']['requested_model']}, {cfg['evaluator']['reasoning']} effort, about {f['evaluator']} calls and {f['evaluator_tokens']:,} tokens; it stops at {cfg['evaluator_calls']} calls or {cfg['evaluator_tokens']:,} tokens.",
              f"The app's agents: about {f['app_tokens']:,} tokens; they stop at {cfg['app_tokens']:,}.",
              f"About {f['minutes']} minutes; no new case starts after {cfg['wall_minutes']}. These are estimates from a rehearsal with stand-ins, not a limit on money."]
    return lines + [f"Not ready: {p}" for p in own_work(cfg)]


# ---------------------------------------------------------------- settings

def own_work(cfg, roles=None):
    """Why this evaluator may not judge these agents: it would look at its own answers. [] when it is another model."""
    models = {r: v["model"] for r, v in roles.items()} if roles else {r: s.model for r, v in cfg["roles"].items() if (s := providers.spec(v.get("provider", "")))}
    return [f"The evaluator is the same model as the {r} agent, so it would judge its own answers. Choose another one for either." for r, m in models.items() if m == cfg["evaluator"]["invocation_id"]]


def load_config(profile, overrides=None, setup_path=None, full=False, inspect=()):
    with open(os.path.join(HERE, "config.toml"), "rb") as f:
        raw = tomllib.load(f)
    cfg = raised({**raw["base"], **raw["profile"]["full" if profile == "progressive" else profile]}, overrides)
    local, setup_path = {}, setup_path or os.path.join(WORK, "live.toml")
    if os.path.exists(setup_path):
        with open(setup_path, "rb") as f:
            local = tomllib.load(f)
    return {**cfg, "profile": profile, "full": full, "inspect": sorted(set(inspect)), "roles": local.get("roles", {}), "accounts": local.get("accounts", {}), "requests_per_minute": local.get("requests_per_minute", {}), "evaluator": raw["evaluator"]}


def code_hash():
    h = hashlib.sha256(pd.code_hash().encode())
    for name in sorted(n for n in os.listdir(HERE) if n.endswith(".py")):
        with open(os.path.join(HERE, name), "rb") as f:
            h.update(name.encode() + f.read().replace(b"\r\n", b"\n"))
    return h.hexdigest()


class Ledger(cr.Ledger):
    def __init__(self, work, run_id):
        super().__init__(work, run_id)
        self.folder = os.path.join(work, TEST, run_id)

    def cost(self, who):
        return [r for r in self.spent() if r.get("who", "evaluator") == who]


def scored(x, case, key, seen, graded, looked=()):
    """One case as plain data for the decision and the report. `graded`: the reviews of its answers."""
    verdicts, claims = review.together(graded)
    r = checks.Reader(case, key, seen, verdicts, claims).run()
    calls = [k for k in seen["calls"] if k["outcome"] != "refused"]
    return {**x, "title": case["title"], "tags": key["tags"], "blocked": seen["blocked"], "rows": r.rows, "gates": {g: v for g, v in r.gates.items() if v}, "gate_status": r.gate_status, "diagnostics": r.diagnostics(),
            "verdicts": verdicts, "claims": claims, "first_verdicts": {k: v for g in graded for k, v in g.get("first", {}).items()}, "defects": {f"{g['step']}: {k}": v for g in graded for k, v in g["defects"].items()}, "blind": list(looked), "seconds": seen["seconds"],
            "calls": len(calls), "waited": round(sum(k["queue"] for k in calls), 1), "provider_seconds": round(sum(k["service"] for k in calls), 1)}


# ---------------------------------------------------------------- one run

class Run(pd.Run):
    """`mode`: "live" or "rejudge". `client`, `bind`, `now` and `say` are replaced in tests."""

    def __init__(self, c, cfg, planned, mode="live", parent=None, run_id=None, work=WORK, command="", client=base.real_client, bind=review.bind, now=time.monotonic, say=print):
        super().__init__(c, cfg, planned, mode, parent, run_id, work, command, client, bind, now, say)
        self.ledger = Ledger(work, self.id)
        self.memo = pd.Memo(self.ledger) if cfg["profile"] != "reliability" else None

    def hashes(self):
        return {"app": code_hash(), "corpus": self.c.digest, "rubric": review.fingerprint(), "formula": scoring.VERSION,
                "config": hashlib.sha256(json.dumps({k: v for k, v in self.cfg.items() if k not in BUDGETS}, sort_keys=True).encode()).hexdigest()}

    def plan(self):
        return {**super().plan(), "test": TEST}

    def execute(self):
        self.before = 0
        if self.resumed:
            plan = self.ledger.plan()
            if changed := [k for k, v in self.hashes().items() if plan["hashes"].get(k) != v]:
                raise ConfigError("the run can't be continued, because this changed since: " + ", ".join(changed))
            self.before = plan["elapsed"]
            self.ledger.update(config=self.cfg)                 # its limits may have been raised
        else:
            self.ledger.create(self.plan())
        self.began = self.now()
        self.pre = base.preflight(self.cfg, self.mode == "live", self.client, self.bind)
        self.pre["accounts"][review.EVALUATOR] = self.cfg["accounts"].get("claude", "claude")       # it may share the account of the app's agents
        self.problems += self.pre["problems"]
        asked = self.pre["roles"] if self.mode == "live" else (Ledger(self.work, self.parent).plan()["who"] or {}).get("roles")
        for p in own_work({**self.cfg, "evaluator": {**self.cfg["evaluator"], "invocation_id": self.pre["evaluator"].get("invocation_id") or self.cfg["evaluator"]["invocation_id"]}}, asked):
            self.pre["problems"].append(p)
            self.problems.append(p)
        self.ledger.update(who={"roles": self.pre["roles"], "evaluator": {**self.pre["evaluator"], "rubric": review.RUBRIC}})
        if not self.problems:
            try:
                with FileLock(os.path.join(self.work, "live.lock")):         # shared with the other benchmarks: the same accounts
                    self._live()
            except TimeoutError:
                self.problems.append("Another live run is using the same accounts.")
        self.ledger.update(elapsed=round(self._elapsed(), 1))
        return self.result()

    def _halt(self, n):
        """Whether the run ends here on purpose: after a broken critical rule, or in the progressive profile after a level that didn't make it."""
        done = self.planned[:n + 1]
        cases = self._cases(done)
        if "failed" in cases[-1]["gate_status"].values():
            self.halted = f"A critical rule was broken in {done[-1]['id']}."
        elif self.cfg["profile"] == "progressive" and (n + 1 == len(self.planned) or self.planned[n + 1]["suite"] != done[-1]["suite"]):
            d = scoring.decide("progressive", scheduled(done), cases, [])
            if d["verdict"] == "FAIL" and d["failed"]:
                self.halted = f"The {d['failed'][0]} level is below its floor."
            elif not scoring.settled(cases):
                self._pause(f"The {done[-1]['suite']} level has open checks, so it can't be told whether to go on.")
        return bool(self.halted or self.paused)

    def _room(self, x):
        """Pauses before a case that wouldn't fit any more, so that nothing is paid for in vain."""
        f, seen = dry(self.c, x["case"], self.cfg["full"]), self.ledger.load("case:" + x["id"])
        app, asked = (0, 0) if self._usable(seen) else (f["app"], f["app_tokens"]), f["judge"] + (f["review"] if self.mode == "live" else 0)
        if seen is not None and self._usable(seen) and not self._waiting(x, seen):
            return
        if self._elapsed() > self.cfg["wall_minutes"] * 60:
            self._pause(f"The limit of {self.cfg['wall_minutes']} minutes was reached (--wall-minutes).")
        elif self.limits.used + app[0] + asked > self.cfg["max_attempts"]:
            self._pause(f"{x['id']} doesn't fit in the ceiling of {self.cfg['max_attempts']} calls any more (--max-attempts).")
        elif not self.budget.room(asked, f["evaluator_tokens"]):
            self._pause(f"{x['id']} doesn't fit in the evaluator's budget of {self.cfg['evaluator_calls']} calls and {self.cfg['evaluator_tokens']:,} tokens any more (--evaluator-calls, --evaluator-tokens).")
        elif not self.meter.budget.room(0, app[1]):
            self._pause(f"{x['id']} doesn't fit in the {self.cfg['app_tokens']:,} tokens of the app's agents any more (--app-tokens).")

    def _reader(self, x, seen):
        return checks.Reader(self.c.cases[x["case"]], self.c.keys[x["case"]], seen).run()

    def _waiting(self, x, seen):
        """The answers of a recorded case that have no usable review yet."""
        r = self._reader(x, seen)
        return [] if seen["blocked"] or any(r.gates.values()) else [i for i in r.artifacts if (g := self.ledger.load(f"output:{x['id']}:{i}")) is None or g.get("problem")]

    # ------------------------------------------------------------------ the evaluator
    def _reviewer(self, name):
        client, folder = self.pre["judge"], harness.new_folder(os.path.join(self.ledger.folder, "data"), "review")
        if isinstance(client, providers.CodexAdapter):          # two reviews never write the same format file
            client = copy.copy(client)
            client.schema_dir = folder + "-schema"
        wire = harness.Wire(name, {review.EVALUATOR: client}, self.limits, purposes=review.PURPOSES)
        return review.Reviewer(wire, folder, self.cfg["evaluator"]["reasoning"], self.token, "lean", self.budget, lambda r: self.ledger.spend({"who": "evaluator", **r}), self.memo)

    # ------------------------------------------------------------------ a case
    def _one(self, x, lost):
        name = "case:" + x["id"]
        seen = self.ledger.load(name)
        if not self._usable(seen):
            if name in lost:
                seen = {"case": x["case"], "steps": [], "calls": [], "breaches": [], "external": [], "seconds": 0,
                        "blocked": {"kind": "uncertain", "why": "a call was sent before the interruption and its answer never arrived; it isn't sent again", "step": ""}}
            else:
                if seen is not None:                            # what the interrupted try did stays on file
                    self.ledger.save(f"{name}:try{len(self.ledger.sends())}", seen)
                seen = self._drive(x, name)
            self.ledger.save(name, seen)
        if seen["blocked"]:
            if seen["blocked"]["kind"] in AGAIN:
                self._pause(f"{x['id']} was interrupted: {seen['blocked']['why']}")
            return
        r = self._reader(x, seen)
        if any(r.gates.values()):
            return                                              # what must not leave isn't shown to the evaluator either, and nothing would outweigh it
        for i in review.inputs(seen, x["case"] in self.cfg["inspect"]) if self.mode == "live" else ():
            if not self.paused:
                self._job(f"input:{x['id']}:{i['id']}", lambda who, i=i: who.look(i))
        whole = {i["step"]: i for i in review.outputs(r, True)}
        for i in review.outputs(r, self.cfg["full"]):
            if not self.paused:
                self._job(f"output:{x['id']}:{i['step']}", lambda who, i=i: review.grade(who, i, None if self.cfg["full"] else whole[i["step"]]))

    def _drive(self, x, name):
        roles = self.pre["roles"]
        setup = {**{r: (roles[r]["provider"], roles[r]["effort"]) for r in roles}, "status": self.pre["status"]}
        folder = harness.new_folder(os.path.join(self.ledger.folder, "data"), "case")
        clients = {pid: self.client(providers.spec(pid), folder + "-schema") for pid in {setup["main"][0], setup["sub"][0]}}
        wire = Tap(name, clients, self.limits, meter=self.meter)
        left = max(1.0, self.cfg["wall_minutes"] * 60 - self._elapsed())
        seen = driver.run_case(self.c.cases[x["case"]], folder, wire, setup, deadline=min(left, self.cfg["case_minutes"] * 60))
        shutil.rmtree(folder, ignore_errors=True)               # the disposable profile of this case
        return seen

    # ------------------------------------------------------------------ the result
    def _cases(self, planned=None):
        out = []
        for x in planned or self.planned:
            seen = self.ledger.load("case:" + x["id"])
            if seen is None:
                continue
            graded = [g for s in seen["steps"] if (g := self.ledger.load(f"output:{x['id']}:{s['id']}"))]
            looked = []
            for i in review.inputs(seen, True):
                if a := self.ledger.load(f"input:{x['id']}:{i['id']}"):
                    looked.append({"id": i["id"], "class": a.get("class"), "action": a.get("action"), "answer": a.get("answer"), "unknown": a.get("unknown"), "problem": a["problem"] or a["defect"]})
            out.append(scored(x, self.c.cases[x["case"]], self.c.keys[x["case"]], seen, graded, looked))
        return out

    def result(self):
        cases, plan, sends = self._cases(), self.ledger.plan(), self.ledger.sends()
        who = plan["who"] or {"roles": {}, "evaluator": {}}
        agents, judged = self.ledger.cost("app"), self.ledger.cost("evaluator")
        d = scoring.decide(self.cfg["profile"], scheduled(self.planned), cases, self.problems)
        return {"format": FORMAT, "test": TEST, "version": VERSION, "run": self.id, "parent": self.parent, "mode": self.mode, "profile": self.cfg["profile"], "sealed": self.c.sealed, "command": self.command, "started": plan["started"], "seconds": plan["elapsed"],
                "hashes": plan["hashes"], "commit": base._git(), **who, "limits": {k: v for k, v in self.cfg.items() if isinstance(v, int) and not isinstance(v, bool)}, "review": "full" if self.cfg["full"] else "efficient", "planned": self.planned, "scheduled": scheduled(self.planned),
                "forecast": forecast(self.c, self.planned, self.cfg, self.mode == "rejudge"), "calibration": self.ledger.load("calibration"), "problems": self.problems, "halted": self.halted, "cases": cases, "decision": d, "diagnostics": scoring.diagnostics(cases),
                "calls": {"app": sum(s["purpose"] not in ("judge", "review") for s in sends), "evaluator": sum(s["purpose"] in ("judge", "review") for s in sends)}, "usage": usage.summary(judged, agents, {k: self.cfg[k] for k in BUDGETS}, 0), "agreement": self._agreement(cases)}

    def _agreement(self, cases):
        """How far a second judgment of the same answers agrees with the first one: on single checks, and on whether anything in an answer was found faulty."""
        if self.mode != "rejudge":
            return None
        old, rows, whole = Ledger(self.work, self.parent), [], []
        for c in cases:
            for step in c["claims"]:
                a, b = old.load(f"output:{c['id']}:{step}"), self.ledger.load(f"output:{c['id']}:{step}")
                if a and b:
                    rows += [(f"{c['id']}: {k}", a["verdicts"][k]["verdict"], v["verdict"]) for k, v in b["verdicts"].items() if k in a["verdicts"]]
                    poor = [bool(g["claims"]) or any(v["verdict"] == "fail" for v in g["verdicts"].values()) for g in (a, b)]
                    whole.append((f"{c['id']}: {step}", *("faulty" if p else "sound" for p in poor)))
        same = lambda r: sum(a == b for _, a, b in r)  # noqa: E731
        return {"same": same(rows), "of": len(rows), "differ": [list(r) for r in rows if r[1] != r[2]], "answers": [same(whole), len(whole)], "answers_differ": [r[0] for r in whole if r[1] != r[2]]}


# ---------------------------------------------------------------- picking a run up again, judging it anew, working it out again

def holdout(work):
    """Where the unpublished variants are kept. Git ignores it."""
    return os.path.join(work, "life_experiment_holdout")


def corpus_of(profile, work, sealed=None):
    if sealed or sealed is None and profile == "holdout":
        if not os.path.isdir(holdout(work)):
            raise ConfigError(f"there are no unpublished variants in {os.path.basename(work)}/life_experiment_holdout yet")
        return corpus.load(holdout(work))
    return corpus.load()


def open_run(run_id, work=WORK, limits=None, **kw):
    plan = Ledger(work, run_id).plan()
    c = corpus_of(plan["profile"], work, plan["sealed"])
    if plan["hashes"]["corpus"] != c.digest:
        raise ConfigError("the cases or their keys changed since that run")
    return Run(c, raised(plan["config"], limits), plan["planned"], plan["mode"], plan["parent"], run_id, work, **kw)


def resume(run_id, work=WORK, limits=None, **kw):
    if Ledger(work, run_id).plan()["state"] == "finished":
        raise ConfigError("this run is finished")
    return open_run(run_id, work, limits, **kw)


def rejudge(cfg, run_id, work=WORK, only=(), **kw):
    """A new run over the recorded cases of another one, or `only` some of them. It calls the evaluator only."""
    old = open_run(run_id, work)
    done = [x for x in old.planned if (seen := old.ledger.load("case:" + x["id"])) and not seen["blocked"] and (not only or x["case"] in only)]
    if not done:
        raise ConfigError("that run has no recorded case to judge")
    run = Run(old.c, cfg, done, "rejudge", run_id, None, work, **kw)
    run.ledger.create(run.plan())
    for x in done:
        run.ledger.save("case:" + x["id"], old.ledger.load("case:" + x["id"]))
    return Run(old.c, cfg, done, "rejudge", run_id, run.id, work, **kw)


def replay(run_id, work=WORK):
    """The result of a recorded run, worked out again from its files. Nothing is called."""
    run = open_run(run_id, work)
    out = run.result()
    out["problems"] = []
    out["decision"] = scoring.decide(run.cfg["profile"], out["scheduled"], out["cases"], [])
    return out
