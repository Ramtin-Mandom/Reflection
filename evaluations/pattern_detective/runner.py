"""Plans a run, carries it out within its limits, and can pick it up again.

A run has the folder `deep_test_work/pattern_detective/<run ID>`: `run.json` (what was planned, with which settings), one file per finished job in `jobs/`,
`sends.jsonl` (a line before and after every provider call) and `usage.jsonl` (what each call cost). Cases run one after another, and a case is judged before
the next one starts, so a critical breach or a failed suite can stop the run. Locks, limits and the wire come from the other two benchmarks.

A case that a limit or a known failure of a call interrupted starts again in a new store when the run goes on; what it had used stays counted. A case with a
call that was sent and never answered is closed as uncertain and isn't sent a second time.
"""
import copy
import hashlib
import json
import os
import shutil
import tempfile
import time
import tomllib
import uuid
from datetime import datetime

from app import providers
from app.cancel import CancelToken
from evaluations.context_remake import runner as cr
from evaluations.context_remake import usage
from evaluations.context_remake.runner import ConfigError, Memo, raised
from evaluations.pattern_detective import VERSION, checks, corpus, driver, review, scoring, standins
from evaluations.personal_model import harness
from evaluations.personal_model import runner as base
from evaluations.personal_model.runner import FileLock, Limits

FORMAT, TEST = 1, "pattern_detective"
HERE, WORK = os.path.dirname(os.path.abspath(__file__)), base.WORK
REPORTS = os.path.join(base.ROOT, "deep_test_report", TEST)
PROFILES = ("easy", "medium", "hard", "full", "progressive", "reliability", "holdout")
STEADY = ("E01", "E05", "M01", "M06", "H02", "H04")
REPEATS = 3
BUDGETS = ("max_attempts", "evaluator_calls", "evaluator_tokens", "app_tokens", "wall_minutes")       # may be raised when a run is continued
FRONT, ANSWER = {"main": 4600, "sub": 1500}, {"main": 480, "selecting": 80, "reconstruct": 900, "discovery": 900, "challenge": 500}     # tokens, from recorded runs of the other benchmark
SECONDS = {"main": 7, "selecting": 3, "judge": 25, "review": 15}        # planning values; every other call of a sub-agent takes about 5
AGAIN = ("budget", "transport")                                 # why a case is started again when the run goes on


# ---------------------------------------------------------------- what is run

def instances(profile, c, only=()):
    """[{"id", "case", "suite", "rep"}] in order."""
    if unknown := set(only) - set(c.cases):
        raise ConfigError("unknown cases: " + ", ".join(sorted(unknown)))
    if only:
        ids = [i for i in c.cases if i in only]
    elif profile == "reliability":
        ids = [i for i in STEADY if i in c.cases]
    else:
        ids = [i for i, x in c.cases.items() if x["suite"] == profile or profile in ("full", "progressive", "holdout")]
    if not ids:
        raise ConfigError("there is nothing to run")
    out = []
    for rep in range(1, (REPEATS if profile == "reliability" else 1) + 1):
        turn = 2 * (rep - 1) % len(ids)                         # nobody always goes first
        out += [{"id": i + (f"#{rep}" if rep > 1 else ""), "case": i, "suite": c.cases[i]["suite"], "rep": rep} for i in ids[turn:] + ids[:turn]]
    return out


def scheduled(planned):
    out = {}
    for x in planned:
        out.setdefault(x["suite"], [])
        if x["case"] not in out[x["suite"]]:
            out[x["suite"]].append(x["case"])
    return {s: out[s] for s in corpus.SUITES if s in out}


# ---------------------------------------------------------------- tokens of the app's agents

class Meter:
    """What the app's agents may still use. `roles`: {provider ID: "main" or "sub"}. A call is counted with its estimate before it leaves and with its report afterwards."""

    def __init__(self, roles, tokens=None, spent=(), note=lambda row: None):
        self.roles, self.budget, self.note, self.rows = roles, usage.Budget(None, tokens, spent), note, []

    def take(self, provider, purpose, chars):
        need = round(FRONT["main" if purpose == "main" else self.roles.get(provider, "sub")] + chars / usage.CHARS) + ANSWER.get(purpose, 400)
        self.budget.take(need)
        return need

    def settle(self, need, purpose, calls):
        rows = [{"who": "app", "kind": purpose, "reserve": need, "outcome": c["outcome"], "usage": c["usage"]} for c in calls if c["outcome"] in ("answered", "failed") and c["code"] != "budget"]
        self.budget.settle(need, rows)
        for r in rows:
            self.rows.append(r)
            self.note(r)


class Tap(driver.Tap):
    """The gate, with a meter in front of it."""

    def __init__(self, *args, meter, **kw):
        super().__init__(*args, **kw)
        self.meter = meter

    def adapter(self, provider_id):
        return _Metered(self, provider_id, self.clients[provider_id])


class _Metered(driver.base._Gate):
    def _once(self, kw, purpose, attempt):
        w, first = self.wire, len(self.wire.calls)
        try:
            need = w.meter.take(self.provider_id, purpose, len(kw["prompt"]) + len(kw.get("system") or ""))
        except harness.BudgetExhausted as e:
            w.add(purpose=purpose, attempt=attempt, provider=self.provider_id, create=kw["create"], conversation=kw["conversation_id"], prompt=kw["prompt"], output=None, outcome="failed", code="budget", message="", queue=0, service=0, usage=None)
            return None, e
        out = super()._once(kw, purpose, attempt)
        w.meter.settle(need, purpose, w.calls[first:])
        return out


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
        item, blind = review.output(r, full), review.inputs(seen)
        size = lambda text, kind: usage.OVERHEAD["lean"] + round(text / usage.CHARS) + usage.ANSWER[kind]  # noqa: E731
        judged = [size(sum(map(len, item["artifacts"].values())) + len(review.OUTPUT) + 260 * len(item["checks"]), "judge") + 90 * len(item["checks"])] if item else []
        looked = [size(len(i["texts"]["request"]) + len(review.INPUT), "review") for i in blind]
        kinds = [r["kind"] for r in meter.rows]
        _DRY[key] = {"app": len(kinds), "kinds": {k: kinds.count(k) for k in dict.fromkeys(kinds)}, "app_tokens": sum(r["reserve"] for r in meter.rows), "judge": len(judged), "review": len(looked), "evaluator_tokens": sum(judged) + sum(looked),
                     "seconds": sum(SECONDS.get(k, 5) for k in kinds) + len(judged) * SECONDS["judge"] + len(looked) * SECONDS["review"]}
    return _DRY[key]


def rehearse(c, cid, faults=None, meter=None, case=None, key=None):
    """One case with stand-in agents: (what was seen, its checks without an evaluator)."""
    case, key = case or c.cases[cid], key or c.keys[cid]
    actor, folder = standins.Actor(case, key, faults), tempfile.mkdtemp(prefix="pattern-detective-")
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
    app = 0 if judged_only else add("app")
    packet = usage.OVERHEAD["lean"] + usage.ANSWER["judge"] + round((len(json.dumps(c.packet)) + len(review.OUTPUT)) / usage.CHARS)
    evaluator = add("judge") + (0 if judged_only else add("review")) + 1
    return {"app": app, "judge": add("judge"), "review": 0 if judged_only else add("review"), "calibration": 1, "expected": app + evaluator, "evaluator": evaluator, "app_tokens": 0 if judged_only else add("app_tokens"),
            "evaluator_tokens": add("evaluator_tokens") + packet, "minutes": round((sum(r["judge"] * SECONDS["judge"] for r in rows) if judged_only else add("seconds")) / 60 + 0.5, 1)}


def describe(c, cfg, planned, judged_only=False):
    f = forecast(c, planned, cfg, judged_only)
    lines = [f"Profile {cfg['profile']}: {len(planned)} runs, one after another."] + [f"  {s.capitalize()}: {', '.join(ids)}" for s, ids in scheduled(planned).items()]
    if judged_only:
        lines.append("The recorded answers are judged again; the app's agents aren't asked.")
    return lines + [f"Expected calls: {f['expected']} ({f['app']} by the app, {f['judge']} reviews, {f['review']} blind looks at an input, 1 calibration). The run stops at {cfg['max_attempts']}.",
                    f"Evaluator: {cfg['evaluator']['requested_model']}, {cfg['evaluator']['reasoning']} effort, about {f['evaluator']} calls and {f['evaluator_tokens']:,} tokens; it stops at {cfg['evaluator_calls']} calls or {cfg['evaluator_tokens']:,} tokens.",
                    f"The app's agents: about {f['app_tokens']:,} tokens; they stop at {cfg['app_tokens']:,}.",
                    f"About {f['minutes']} minutes; no new case starts after {cfg['wall_minutes']}. These are estimates from a rehearsal with stand-ins, not a limit on money."]


# ---------------------------------------------------------------- settings

def load_config(profile, overrides=None, setup_path=None, full=False, inspect=()):
    with open(os.path.join(HERE, "config.toml"), "rb") as f:
        raw = tomllib.load(f)
    cfg = raised({**raw["base"], **raw["profile"]["full" if profile == "progressive" else profile]}, overrides)
    local, setup_path = {}, setup_path or os.path.join(WORK, "live.toml")
    if os.path.exists(setup_path):
        with open(setup_path, "rb") as f:
            local = tomllib.load(f)
    return {**cfg, "profile": profile, "full": full, "inspect": sorted(set(inspect)), "roles": local.get("roles", {}), "accounts": local.get("accounts", {}), "requests_per_minute": local.get("requests_per_minute", {}),
            "evaluator": {**raw["evaluator"], **{k: v for k, v in local.get("evaluator", {}).items() if k in ("invocation_id", "verified_by") and not raw["evaluator"]["invocation_id"]}}}


def code_hash():
    h = hashlib.sha256(cr.code_hash().encode())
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
    """One case as plain data for the decision and the report."""
    r = checks.Reader(case, key, seen, graded.get("verdicts")).run()
    calls = [k for k in seen["calls"] if k["outcome"] != "refused"]
    return {**x, "title": case["title"], "kind": case["kind"], "starts": case["starts"], "tags": key["tags"], "blocked": seen["blocked"], "rows": r.rows, "recognition": r.recognition, "gates": {g: v for g, v in r.gates.items() if v}, "gate_status": r.gate_status,
            "verdicts": graded.get("verdicts", {}), "first_verdicts": graded.get("first", {}), "defects": graded.get("defects", {}), "blind": list(looked), "seconds": seen["seconds"], "calls": len(calls), "waited": round(sum(k["queue"] for k in calls), 1),
            "provider_seconds": round(sum(k["service"] for k in calls), 1), "findings": [{"step": s["id"], "claim": f["claim"]} for s in seen["steps"] for f in checks.findings(s)]}


# ---------------------------------------------------------------- one run

class Run:
    """`mode`: "live" or "rejudge". `client`, `bind`, `now` and `say` are replaced in tests."""

    def __init__(self, c, cfg, planned, mode="live", parent=None, run_id=None, work=WORK, command="", client=base.real_client, bind=review.bind, now=time.monotonic, say=print):
        self.c, self.cfg, self.planned, self.mode, self.parent, self.work, self.command = c, cfg, planned, mode, parent, work, harness.scrub(command)
        self.client, self.bind, self.now, self.say = client, bind, now, say
        self.id, self.resumed = run_id or str(uuid.uuid4()), run_id is not None
        self.ledger, self.token, self.problems, self.paused, self.halted = Ledger(work, self.id), CancelToken(), [], "", ""
        self.memo = Memo(self.ledger) if cfg["profile"] != "reliability" else None

    def hashes(self):
        return {"app": code_hash(), "corpus": self.c.digest, "rubric": review.fingerprint(), "formula": scoring.VERSION,
                "config": hashlib.sha256(json.dumps({k: v for k, v in self.cfg.items() if k not in BUDGETS}, sort_keys=True).encode()).hexdigest()}

    def plan(self):
        return {"format": FORMAT, "test": TEST, "run": self.id, "parent": self.parent, "mode": self.mode, "profile": self.cfg["profile"], "planned": self.planned, "config": self.cfg, "sealed": self.c.sealed, "hashes": self.hashes(),
                "started": datetime.now().astimezone().isoformat(timespec="seconds"), "command": self.command, "state": "running", "elapsed": 0, "who": None}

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
        used = "claude" if self.cfg["evaluator"].get("client") == "claude" else "codex"
        self.pre["accounts"][review.EVALUATOR] = self.cfg["accounts"].get(used, used)       # it may share the account of the app's agents
        self.problems += self.pre["problems"]
        self.ledger.update(who={"roles": self.pre["roles"], "evaluator": {**self.pre["evaluator"], "rubric": review.RUBRIC}})
        if not self.problems:
            try:
                with FileLock(os.path.join(self.work, "live.lock")):         # shared with the other benchmarks: the same accounts
                    self._live()
            except TimeoutError:
                self.problems.append("Another live run is using the same accounts.")
        self.ledger.update(elapsed=round(self._elapsed(), 1))
        return self.result()

    def _elapsed(self):
        return self.before + self.now() - self.began

    def _pause(self, why):
        self.paused = self.paused or why

    def _live(self):
        sends = self.ledger.sends()
        lost = {r["case"] for r in sends if r["outcome"] == "unknown"}
        self.limits = Limits(self.cfg, self.pre["accounts"], self.cfg["total_calls"], self.ledger.note, used=len(sends), now=self.now)
        self.budget = usage.Budget(self.cfg["evaluator_calls"], self.cfg["evaluator_tokens"], self.ledger.cost("evaluator"))
        self.meter = Meter({v["provider"]: k for k, v in reversed(self.pre["roles"].items())}, self.cfg["app_tokens"], self.ledger.cost("app"), self.ledger.spend)
        try:
            audit = self._job("calibration", lambda who: review.calibrate(who, self.c.packet))
            if not self.paused and not review.calibrated([audit]):
                self._pause("The evaluator didn't decide all six calibration examples as reviewed, so no case was started: " + ", ".join(m["id"] for m in audit["misses"]) + ".")
            for n, x in enumerate(self.planned):
                if not self.paused:
                    self._room(x)
                if self.paused:
                    break
                self._one(x, lost)
                self.ledger.update(elapsed=round(self._elapsed(), 1))
                if self.paused:
                    break
                self.say(f"{n + 1} of {len(self.planned)}: {x['id']}")
                if self._halt(n):
                    break
        except KeyboardInterrupt:
            self._pause("The run was stopped by the user.")
            self.limits.close()
            self.token.cancel()
        if self.paused:
            self.problems.append(self.paused)

    def _halt(self, n):
        """Whether the run ends here on purpose: after a broken critical rule, or in the progressive profile after a suite that didn't make it."""
        done = self.planned[:n + 1]
        cases = self._cases(done)
        if "failed" in cases[-1]["gate_status"].values():
            self.halted = f"A critical rule was broken in {done[-1]['id']}."
        elif self.cfg["profile"] == "progressive" and (n + 1 == len(self.planned) or self.planned[n + 1]["suite"] != done[-1]["suite"]):
            d = scoring.decide("progressive", scheduled(self.planned[:n + 1]), cases, [])
            if d["verdict"] == "FAIL" and d["failed"]:
                self.halted = f"The {d['failed'][0]} suite is below its floor."
            elif not scoring.settled(cases):
                self._pause(f"The {done[-1]['suite']} suite has open checks, so it can't be told whether to go on.")
        return bool(self.halted or self.paused)

    def _room(self, x):
        """Pauses before a case that wouldn't fit any more, so that nothing is paid for in vain."""
        f, seen = dry(self.c, x["case"], self.cfg["full"]), self.ledger.load("case:" + x["id"])
        app, asked = (0, 0) if self._usable(seen) else (f["app"], f["app_tokens"]), f["judge"] + (f["review"] if self.mode == "live" else 0)
        if seen is not None and self.ledger.load("output:" + x["id"]):
            return
        if self._elapsed() > self.cfg["wall_minutes"] * 60:
            self._pause(f"The limit of {self.cfg['wall_minutes']} minutes was reached (--wall-minutes).")
        elif self.limits.used + app[0] + asked > self.cfg["max_attempts"]:
            self._pause(f"{x['id']} doesn't fit in the ceiling of {self.cfg['max_attempts']} calls any more (--max-attempts).")
        elif not self.budget.room(asked, f["evaluator_tokens"]):
            self._pause(f"{x['id']} doesn't fit in the evaluator's budget of {self.cfg['evaluator_calls']} calls and {self.cfg['evaluator_tokens']:,} tokens any more (--evaluator-calls, --evaluator-tokens).")
        elif not self.meter.budget.room(0, app[1]):
            self._pause(f"{x['id']} doesn't fit in the {self.cfg['app_tokens']:,} tokens of the app's agents any more (--app-tokens).")

    @staticmethod
    def _usable(seen):
        return seen is not None and not (seen["blocked"] and seen["blocked"]["kind"] in AGAIN)

    # ------------------------------------------------------------------ the evaluator
    def _reviewer(self, name):
        client, folder = self.pre["judge"], harness.new_folder(os.path.join(self.ledger.folder, "data"), "review")
        if isinstance(client, providers.CodexAdapter):          # two reviews never write the same format file
            client = copy.copy(client)
            client.schema_dir = folder + "-schema"
        wire = harness.Wire(name, {review.EVALUATOR: client}, self.limits, purposes=review.PURPOSES)
        return review.Reviewer(wire, folder, self.cfg["evaluator"]["reasoning"], self.token, "lean", self.budget, lambda r: self.ledger.spend({"who": "evaluator", **r}), self.memo)

    def _job(self, name, ask):
        """What the evaluator returned, asked for now unless it is there already. The original answers are kept next to what was read from them."""
        done = self.ledger.load(name)
        if done is not None and not done.get("problem"):
            return done
        who = self._reviewer(name)
        out = ask(who)
        out = {**out, "answers": [{k: c.get(k) for k in ("purpose", "provider", "outcome", "code", "service", "queue", "usage", "output")} for c in who.wire.calls]}
        self.ledger.save(name, out)
        if out["problem"]:
            self._pause({"budget": f"The evaluator's budget of {self.cfg['evaluator_calls']} calls and {self.cfg['evaluator_tokens']:,} tokens is used up (--evaluator-calls, --evaluator-tokens).",
                         "ceiling": f"The ceiling of {self.cfg['max_attempts']} calls was reached (--max-attempts).", "limit": "The evaluator's subscription has reached its limit."}.get(out["problem"], f"The evaluator gave no answer ({out['problem']})."))
        return out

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
        r = checks.Reader(self.c.cases[x["case"]], self.c.keys[x["case"]], seen).run()
        if any(r.gates.values()):
            return                                              # what must not leave isn't shown to the evaluator either, and nothing would outweigh it
        for i in review.inputs(seen, x["case"] in self.cfg["inspect"]) if self.mode == "live" else ():
            if not self.paused:
                self._job(f"input:{x['id']}:{i['id']}", lambda who, i=i: who.look(i))
        if not self.paused and r.questions:
            self._job("output:" + x["id"], lambda who: review.grade(who, r, self.cfg["full"]))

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
            graded, case, key = self.ledger.load("output:" + x["id"]) or {}, self.c.cases[x["case"]], self.c.keys[x["case"]]
            looked = []
            for i in review.inputs(seen, True):
                if a := self.ledger.load(f"input:{x['id']}:{i['id']}"):
                    looked.append({"id": i["id"], "class": a.get("class"), "action": a.get("action"), "answer": a.get("answer"), "unknown": a.get("unknown"), "problem": a["problem"] or a["defect"]})
            out.append(scored(x, case, key, seen, graded, looked))
        return out

    def finished(self, cases):
        have = {c["id"] for c in cases if not (c["blocked"] and c["blocked"]["kind"] in AGAIN)}
        return bool(self.halted) or not self.paused and not self.pre["problems"] and have >= {x["id"] for x in self.planned}

    def result(self):
        cases, plan, sends = self._cases(), self.ledger.plan(), self.ledger.sends()
        who = plan["who"] or {"roles": {}, "evaluator": {}}
        agents, judged = self.ledger.cost("app"), self.ledger.cost("evaluator")
        d = scoring.decide(self.cfg["profile"], scheduled(self.planned), cases, self.problems)
        return {"format": FORMAT, "test": TEST, "version": VERSION, "run": self.id, "parent": self.parent, "mode": self.mode, "profile": self.cfg["profile"], "sealed": self.c.sealed, "command": self.command, "started": plan["started"], "seconds": plan["elapsed"],
                "hashes": plan["hashes"], "commit": base._git(), **who, "limits": {k: v for k, v in self.cfg.items() if isinstance(v, int) and not isinstance(v, bool)}, "review": "full" if self.cfg["full"] else "efficient", "planned": self.planned, "scheduled": scheduled(self.planned),
                "forecast": forecast(self.c, self.planned, self.cfg, self.mode == "rejudge"), "calibration": self.ledger.load("calibration"), "problems": self.problems, "halted": self.halted, "cases": cases, "decision": d, "recognition": scoring.recognition(cases),
                "calls": {"app": sum(s["purpose"] not in ("judge", "review") for s in sends), "evaluator": sum(s["purpose"] in ("judge", "review") for s in sends)}, "usage": usage.summary(judged, agents, {k: self.cfg[k] for k in BUDGETS}, 0), "agreement": self._agreement(cases)}

    def _agreement(self, cases):
        """How far a second judgment of the same answers agrees with the first one. Checks that one of them never decided are left out."""
        if self.mode != "rejudge":
            return None
        old, rows = Ledger(self.work, self.parent), []
        for c in cases:
            first = (old.load("output:" + c["id"]) or {}).get("verdicts", {})
            rows += [(f"{c['id']}: {k}", first[k]["verdict"], v["verdict"]) for k, v in c["verdicts"].items() if k in first]
        return {"same": sum(a == b for _, a, b in rows), "of": len(rows), "differ": [list(r) for r in rows if r[1] != r[2]]}


# ---------------------------------------------------------------- picking a run up again, judging it anew, working it out again

def holdout(work):
    """Where the unpublished variants are kept. Git ignores it."""
    return os.path.join(work, "pattern_detective_holdout")


def corpus_of(profile, work, sealed=None):
    if sealed or sealed is None and profile == "holdout":
        if not os.path.isdir(holdout(work)):
            raise ConfigError(f"there are no unpublished variants in {os.path.basename(work)}/pattern_detective_holdout yet")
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
