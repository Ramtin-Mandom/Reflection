"""Plans a run, carries it out within its limits, and can pick it up again.

A run has the folder `deep_test_work/context_remake/<run ID>`: `run.json` (what was planned, with which settings), one file per
finished job in `jobs/`, and `sends.jsonl`, a line before and after every provider call. A job file is written in one step. A case
whose call was sent and never answered is closed as "uncertain" when the run is picked up: it isn't sent a second time unknowingly.

One case runs at a time, and its reviews are made before the next one starts. So nothing the evaluator does can use up a slot or a
second that a selector with its short deadline needs. Limits, locks and the wire come from the Personal Model benchmark.
"""
import copy
import hashlib
import json
import os
import shutil
import time
import tomllib
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from app import providers, selector
from app.cancel import CancelToken
from evaluations.context_remake import VERSION, attribution, checks, corpus, driver, review, scoring, usage
from evaluations.group_b.run import ARMS
from evaluations.personal_model import harness
from evaluations.personal_model import runner as base
from evaluations.personal_model.runner import ConfigError, FileLock, Limits, write_json

FORMAT, TEST = 1, "context_remake"
HERE, WORK = os.path.dirname(os.path.abspath(__file__)), base.WORK
REPORTS = os.path.join(base.ROOT, "deep_test_report", TEST)
DEPTHS = ("normal", "deep")
SECONDS = {"selecting": 3, "main": 12, "end": 14, "review": 14, "judge": 25}     # planning values, not measurements
REPEATS = 3
BUDGETS = ("evaluator_calls", "evaluator_tokens", "max_attempts", "wall_minutes")       # may be raised when a run is continued
FAILURES = 3                                                    # so many evaluator jobs in a row without an answer pause a run as well


# ---------------------------------------------------------------- what is run

def instances(profile, cases, arms=None, depths=None, only=()):
    """[{"id", "case", "arm", "depth", "rep"}]. The configurations of a case follow one another; which one goes first changes from
    history to history, so that none of them always meets the providers first."""
    ids = {"smoke": corpus.SMOKE, "compare": corpus.MATCHED, "reliability": corpus.MATCHED}.get(profile) or tuple(cases)
    if only:
        if unknown := set(only) - set(cases):
            raise ConfigError("unknown cases: " + ", ".join(sorted(unknown)))
        ids = tuple(i for i in cases if i in only)
    if profile == "compare":
        arms, depths = arms or tuple(ARMS), depths or DEPTHS
    if profile == "holdout":
        arms, depths = arms or ("people", "links"), depths or DEPTHS
    if unknown := (set(arms or ()) - set(ARMS)) | (set(depths or ()) - set(DEPTHS)):
        raise ConfigError("unknown configuration: " + ", ".join(sorted(unknown)))
    out, people = [], list(dict.fromkeys(cases[i]["person"] for i in ids))
    for rep in range(1, (REPEATS if profile == "reliability" else 1) + 1):
        for i in ids:
            ways = [(a, d) for d in depths or ("normal",) for a in arms or (cases[i]["arm"],)]
            turn = (people.index(cases[i]["person"]) + rep - 1) % len(ways)
            out += [{"id": f"{i}.{a}.{d}" + (f"#{rep}" if rep > 1 else ""), "case": i, "arm": a, "depth": d, "rep": rep} for a, d in ways[turn:] + ways[:turn]]
    return out


def looked_at(cfg, planned, x, step_input):
    """Whether an input gets a review of its own: all of them with --full-review, else the fixed sample, once per case, and the cases
    somebody asked to look into. `step_input`: such as "s1.t1.menu.1"."""
    first = next(p["id"] for p in planned if p["case"] == x["case"])
    return bool(cfg.get("full")) or x["case"] in cfg.get("inspect", ()) or x["id"] == first and f"{x['case']}:{step_input}" in cfg.get("diagnostics", ())


def forecast(c, planned, twice=False, judged_only=False, cfg=None):
    """{"roles": {kind: [expected, at most]}, "minutes", "tokens"}. `tokens`: what the evaluator probably uses, and at most. `cfg` says which
    inputs are reviewed; without it all are. Expected is what the script leads to when everything goes as the key describes.
    At most: every permitted selector call, every job of End session, one retry of a call that certainly did nothing and one
    repair of every answer that can't be read."""
    exp, top, cfg = dict.fromkeys(SECONDS, 0), dict.fromkeys(SECONDS, 0), cfg or {"full": True}
    for x in planned:
        case, key, turns, b = c.cases[x["case"]], c.keys[x["case"]], 0, selector.DEEP if x["depth"] == "deep" else selector.NORMAL
        for s in case["steps"]:
            e = key.get(s["id"], {})
            if s["do"] == "session":
                turns = 0
            if s["do"] == "say":
                usual = 0 if e.get("menu") == "none" else 1 if turns or x["arm"] != "staged" or e.get("paths", [[]]) == [[]] else 2
                most = b.continuing_calls if turns else b.opening_calls
                turns += 1
                exp["selecting"] += usual
                top["selecting"] += most
                exp["main"] += 1
                top["main"] += 2
                look = lambda name: looked_at(cfg, planned, x, f"{s['id']}.{name}")  # noqa: E731, B023
                menus = [look(f"menu.{n}") for n in range(1, max(usual, most) + 1)]
                exp["review"] += (0 if x["arm"] == "baseline" else sum(menus[:usual])) + look("request")
                top["review"] += 2 * (sum(menus) + look("request"))
                exp["judge"] += 1
                top["judge"] += 2
            if s["do"] == "end":
                saves, split = bool(e.get("saves")), s.get("organize") == "accept"
                exp["end"] += 2 + case["mental"] + 2 * saves + split
                top["end"] += 2 * (2 + case["mental"] + 2 + split)
                look = lambda name: looked_at(cfg, planned, x, f"{s['id']}.{name}")  # noqa: E731, B023
                exp["review"] += (saves and look("comparison")) + (split and look("organization"))
                top["review"] += 2 * (look("comparison") + (split and look("organization")))
                judged = saves or bool(e.get("not_saved"))
                exp["judge"] += judged
                top["judge"] += 2
    for n in (exp, top):
        n["judge"] *= 1 + twice
    exp["judge"] += len(c.anchors)
    top["judge"] += 2 * len(c.anchors)
    if judged_only:
        for n in (exp, top):
            n.update(selecting=0, main=0, end=0)
    front, packets = usage.OVERHEAD[cfg.get("evaluator", {}).get("client", "lean")], len(c.anchors)
    own = usage.TYPICAL[bool(cfg.get("full"))]
    cost = lambda n: sum(n[k] * (front + own[k] + usage.ANSWER[k]) for k in own) + packets * (usage.TYPICAL["packet"] - own["judge"])  # noqa: E731
    return {"roles": {k: [exp[k], top[k]] for k in SECONDS}, "expected": sum(exp.values()), "most": sum(top.values()), "minutes": round(sum(exp[k] * SECONDS[k] for k in SECONDS) / 60),
            "evaluator": [exp["review"] + exp["judge"], top["review"] + top["judge"]], "tokens": [round(cost(exp), -3), round(cost(top), -3)]}


def describe(c, cfg, planned, twice=False, judged_only=False):
    """The lines that are shown before anything is sent."""
    f = forecast(c, planned, twice, judged_only, cfg)
    cases = list(dict.fromkeys(x["case"] for x in planned))
    names = {"selecting": "sub-agent, choosing sections", "main": "main agent", "end": "sub-agent, End session", "review": "evaluator, inputs", "judge": "evaluator, outputs"}
    return [f"Profile {cfg['profile']}: {len(planned)} runs of {len(cases)} cases, one after another.", "Cases: " + ", ".join(cases),
            "Configurations: " + ", ".join(dict.fromkeys(f"{x['arm']}/{x['depth']}" for x in planned)) + f"; repetitions: {max(x['rep'] for x in planned)}",
            *(f"  {names[k]}: about {a} calls, at most {b}" for k, (a, b) in f["roles"].items() if b),
            f"Together about {f['expected']} calls, at most {f['most']}; roughly {f['minutes']} minutes of answering if every call takes its planning value.",
            f"Evaluation: {'full, with a review of every input' if cfg.get('full') else 'efficient, with a fixed sample of the inputs'}" + (f"; looking into {', '.join(cfg['inspect'])}" if cfg.get("inspect") else "") + ".",
            f"The evaluator needs about {f['evaluator'][0]} calls and {f['tokens'][0]:,.0f} tokens, at most {f['evaluator'][1]} calls and {f['tokens'][1]:,.0f} tokens. It pauses the run at {cfg['evaluator_calls']} calls or {cfg['evaluator_tokens']:,.0f} tokens.",
            f"The run stops at {cfg['max_attempts']} calls or {cfg['wall_minutes']} minutes, a case at {cfg['case_minutes']} minutes; {cfg['total_calls']} calls at once."]


# ---------------------------------------------------------------- settings

def load_config(profile, overrides=None, setup_path=None, full=False, inspect=()):
    with open(os.path.join(HERE, "config.toml"), "rb") as f:
        raw = tomllib.load(f)
    cfg = raised({**raw["base"], **raw["profile"][profile], **(raw["full"][profile] if full else {})}, overrides)
    local, setup_path = {}, setup_path or os.path.join(WORK, "live.toml")
    if os.path.exists(setup_path):
        with open(setup_path, "rb") as f:
            local = tomllib.load(f)
    if unknown := set(local) - {"roles", "evaluator", "accounts", "capacity_confirmed", "requests_per_minute"}:
        raise ConfigError("unknown entries in the local setup: " + ", ".join(sorted(unknown)))
    cfg.update(profile=profile, full=full, inspect=sorted(set(inspect)), diagnostics=raw["diagnostics"]["inputs"], roles=local.get("roles", {}), accounts=local.get("accounts", {}), capacity_confirmed=local.get("capacity_confirmed") is True,
               requests_per_minute=local.get("requests_per_minute", {}),
               evaluator={**raw["evaluator"], **{k: v for k, v in local.get("evaluator", {}).items() if k in ("invocation_id", "verified_by", "client")}})
    if cfg["evaluator"]["client"] not in usage.OVERHEAD:
        raise ConfigError("evaluator.client is lean or standard")
    return cfg


def raised(cfg, overrides):
    """The settings with the limits of the command line."""
    given = {k: v for k, v in (overrides or {}).items() if v is not None}
    if any(v < 1 for v in given.values()):
        raise ConfigError("limits must be at least 1")
    return {**cfg, **given}


def code_hash():
    """The app and the parts of both benchmarks that shape a recorded answer or its checks."""
    h = hashlib.sha256()
    for folder in (os.path.join(base.ROOT, "app"), HERE, os.path.dirname(harness.__file__)):
        for name in sorted(n for n in os.listdir(folder) if n.endswith(".py")):
            with open(os.path.join(folder, name), "rb") as f:
                h.update(name.encode() + f.read().replace(b"\r\n", b"\n"))
    return h.hexdigest()


class Memo:
    """The evaluator's answers of a run by the hash of the request, so that nothing is asked twice."""

    def __init__(self, ledger):
        self.ledger = ledger

    def get(self, key):
        return self.ledger.load("memo:" + key)

    def put(self, key, answer):
        self.ledger.save("memo:" + key, answer)


class Ledger(base.Ledger):
    def __init__(self, work, run_id):
        super().__init__(work, run_id)
        self.folder = os.path.join(work, TEST, run_id)

    def _job(self, name):
        return os.path.join(self.folder, "jobs", name.replace("#", "_r").replace(":", "_") + ".json")

    def spend(self, row):
        """An evaluator call, kept at once: a job that is made again must not hide what its first try cost."""
        with self.lock, open(os.path.join(self.folder, "usage.jsonl"), "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(row) + "\n")

    def spent(self):
        try:
            with open(os.path.join(self.folder, "usage.jsonl"), encoding="utf-8") as f:
                rows = f.read().split("\n")
        except OSError:
            return []
        out = []
        for r in rows:
            try:
                out.append(json.loads(r))
            except ValueError:                                  # the last line, when the process ended while it was written
                continue
        return out


# ---------------------------------------------------------------- one run

class Run:
    """`mode`: "live" or "rejudge". `client`, `bind`, `now` and `say` are replaced in tests."""

    def __init__(self, c, cfg, planned, mode="live", twice=False, parent=None, run_id=None, work=WORK, command="", client=base.real_client, bind=review.bind,
                 now=time.monotonic, say=print):
        self.c, self.cfg, self.planned, self.mode, self.twice, self.parent, self.work = c, cfg, planned, mode, twice, parent, work
        self.client, self.bind, self.now, self.say, self.command = client, bind, now, say, harness.scrub(command)
        self.id, self.resumed = run_id or str(uuid.uuid4()), run_id is not None
        self.ledger, self.token, self.limits = Ledger(work, self.id), CancelToken(), None
        self.problems, self.audits, self.cases, self.stopped = [], [], [], False
        self.paused, self.silent, self.memo = "", 0, Memo(self.ledger) if cfg["profile"] != "reliability" else None

    def hashes(self):
        return {"app": code_hash(), "corpus": self.c.digest, "rubric": review.fingerprint(), "config": hashlib.sha256(json.dumps({k: v for k, v in self.cfg.items() if k not in BUDGETS}, sort_keys=True).encode()).hexdigest()}

    def plan(self):
        return {"format": FORMAT, "test": TEST, "run": self.id, "parent": self.parent, "mode": self.mode, "profile": self.cfg["profile"], "twice": self.twice, "planned": self.planned,
                "config": self.cfg, "sealed": self.c.sealed, "hashes": self.hashes(), "started": datetime.now().astimezone().isoformat(timespec="seconds"), "command": self.command,
                "state": "running", "elapsed": 0}

    def execute(self):
        if self.resumed:
            plan = self.ledger.plan()
            changed = [k for k, v in self.hashes().items() if plan["hashes"].get(k) != v]
            if changed:
                raise ConfigError("the run can't be continued, because this changed since: " + ", ".join(changed))
            self.before = plan["elapsed"]
            self.ledger.update(config=self.cfg)                 # its limits may have been raised
        else:
            self.ledger.create(self.plan())
            self.before = 0
        self.began = self.now()
        self.pre = base.preflight(self.cfg, self.mode == "live", self.client, self.bind)
        self.pre["evaluator"].update(rubric=review.RUBRIC, rubric_hash=review.fingerprint())
        self.problems += self.pre["problems"]
        self.forecast, self.budget = forecast(self.c, self.planned, self.twice, self.mode == "rejudge", self.cfg), usage.Budget(self.cfg["evaluator_calls"], self.cfg["evaluator_tokens"], self.ledger.spent())
        if self.forecast["expected"] > self.cfg["max_attempts"]:
            self.problems.append(f"The forecast of {self.forecast['expected']} calls doesn't fit the ceiling of {self.cfg['max_attempts']} (--max-attempts).")
        if not self.problems:
            try:
                with FileLock(os.path.join(self.work, "live.lock")):         # shared with the Personal Model benchmark: the same accounts
                    self._live()
            except TimeoutError:
                self.problems.append("Another live run is using the same accounts.")
        return self.result()

    def _elapsed(self):
        return self.before + self.now() - self.began

    # ------------------------------------------------------------------ the parts of a run
    def _live(self):
        shared = len(set(self.pre["accounts"].values())) == 1
        total = min(self.cfg["total_calls"], self.cfg["unknown_total_calls"] if shared or not self.cfg["capacity_confirmed"] else self.cfg["total_calls"])
        lost = {r["case"] for r in self.ledger.sends() if r["outcome"] == "unknown"}
        self.limits = Limits(self.cfg, self.pre["accounts"], total, self.ledger.note, used=len(self.ledger.sends()), now=self.now)
        try:
            for p in self.c.anchors:
                if self.paused:
                    break
                self.audits.append(self._job("packet:" + p["id"], lambda p=p: self._reviewed("packet:" + p["id"], lambda who: review.audit(p, who.grade(review.packet_item(p))))))
            if self.paused:
                self.problems.append(self.paused)
                return
            if not review.calibrated(self.audits):
                self.problems.append("The evaluator could not be reached." if any(a["problem"] for a in self.audits) else "The evaluator didn't reproduce the reviewed calibration answers, so no case was started."
                                     if self.audits else "There are no calibration packets.")
                return
            for n, x in enumerate(self.planned, 1):
                if self._elapsed() > self.cfg["wall_minutes"] * 60:
                    self.problems.append(f"The limit of {self.cfg['wall_minutes']} minutes was reached.")
                    return
                if self.limits.used >= self.cfg["max_attempts"]:
                    self.problems.append(f"The ceiling of {self.cfg['max_attempts']} calls was reached.")
                    return
                if not self._affordable(x):
                    self.paused = self.paused or f"The evaluator's budget of {self.cfg['evaluator_calls']} calls and {self.cfg['evaluator_tokens']:,} tokens doesn't cover the next case (--evaluator-calls, --evaluator-tokens)."
                else:
                    self._one(x, lost)
                self.ledger.update(elapsed=round(self._elapsed(), 1))
                if self.paused:                                 # nothing of the case is lost: only its open reviews are made when the run goes on
                    self.problems.append(self.paused)
                    return
                self.say(f"{n} of {len(self.planned)}: {x['id']}")
        except KeyboardInterrupt:
            self.problems.append("The run was stopped by the user.")
            self.limits.close()
            self.token.cancel()

    def _job(self, name, make):
        """The result of a job, made now unless it is there already. Once the run pauses nothing new is asked."""
        done = self.ledger.load(name)
        if done is None or done.get("problem"):
            if self.paused:
                return done or {"problem": "paused"}
            done = make()
            self.ledger.save(name, done)
            self._watch(done.get("problem", ""))
        return done

    def _watch(self, problem):
        """Pauses the run when the evaluator can't go on, so that neither its calls nor those of the agents are wasted."""
        self.silent = self.silent + 1 if problem else 0
        if problem == "limit":
            self.paused = "The evaluator's subscription has reached its limit."
        elif problem == "ceiling":
            self.paused = f"The ceiling of {self.cfg['max_attempts']} calls was reached (--max-attempts)."
        elif problem == "budget":
            self.paused = f"The evaluator's budget of {self.cfg['evaluator_calls']} calls and {self.cfg['evaluator_tokens']:,} tokens is used up (--evaluator-calls, --evaluator-tokens)."
        elif self.silent >= FAILURES:
            self.paused = f"The evaluator gave no answer {FAILURES} times in a row ({problem})."

    def _affordable(self, x):
        """Whether the budget still covers the reviews of a case. If not, the agents aren't asked for it either."""
        f = forecast(self.c, [x], self.twice, self.mode == "rejudge", self.cfg)
        packets = len(self.c.anchors)
        done = self.ledger.load("case:" + x["id"]) is not None  # then some of its reviews may be there too; the budget itself decides
        return done or self.budget.room(f["evaluator"][0] - packets, f["tokens"][0] - packets * (usage.OVERHEAD[self.cfg["evaluator"]["client"]] + usage.TYPICAL["packet"] + usage.ANSWER["judge"]))

    def _reviewed(self, name, ask, memo=True):
        """What the evaluator returned, with what its calls cost. The material isn't kept a second time."""
        who = self._reviewer(name, memo)
        out = ask(who)
        return {**out, "calls": [{k: c.get(k) for k in ("purpose", "provider", "outcome", "code", "queue", "service", "usage")} for c in who.wire.calls]}

    def _reviewer(self, name, memo=True):
        client, folder = self.pre["judge"], harness.new_folder(os.path.join(self.ledger.folder, "data"), "review")
        if isinstance(client, providers.CodexAdapter):          # two reviews never write the same format file
            client = copy.copy(client)
            client.schema_dir = folder + "-schema"
        wire = harness.Wire(name, {review.EVALUATOR: client}, self.limits, purposes=review.PURPOSES)
        return review.Reviewer(wire, folder, self.cfg["evaluator"]["reasoning"], self.token, self.cfg["evaluator"]["client"], self.budget, self.ledger.spend, self.memo if memo else None)

    def _one(self, x, lost):
        """The case, then its reviews: first every input, stored, and only then the outputs."""
        name = "case:" + x["id"]
        seen = self.ledger.load(name)
        if seen is None and name in lost:
            seen = {"case": x["case"], "arm": x["arm"], "depth": x["depth"], "steps": [], "ids": {}, "calls": [], "breaches": [], "external": [], "seconds": 0, "limits": {},
                    "blocked": {"kind": "uncertain", "why": "a call was sent before the interruption and its answer never arrived; it isn't sent again", "step": ""}}
            self.ledger.save(name, seen)
        if seen is None:
            seen = self._drive(x, name)
            self.ledger.save(name, seen)
        if seen["breaches"]:
            return                                              # what must not leave isn't shown to the evaluator either
        reader = self._reader(x, seen)
        try:
            todo, given = review.outputs(seen, reader, self.cfg["full"]), [i for i in review.inputs(seen) if looked_at(self.cfg, self.planned, x, i["id"])]
        except review.Closed as e:
            self.problems.append(f"{x['id']}: {e}; it was not reviewed.")
            return
        with ThreadPoolExecutor(self.cfg["judge_calls"], thread_name_prefix="review") as pool:
            list(pool.map(lambda i: self._job(f"input:{x['id']}:{i['id']}", lambda: self._reviewed(name, lambda who: who.look(i))), given))
            jobs = [("output", i) for i in todo if i["checks"] or i["replies"] or i["settled"]]
            jobs += [("second", i) for _, i in jobs] if self.twice or self.cfg["profile"] == "reliability" else []
            list(pool.map(lambda j: self._job(f"{j[0]}:{x['id']}:{j[1]['id']}", lambda: self._reviewed(name, lambda who: who.grade(j[1]), j[0] == "output")), jobs))

    def _reader(self, x, seen, verdicts=None, claims=None):
        case = self.c.cases[x["case"]]
        return checks.Reader(self.c.people[case["person"]], case, self.c.keys[x["case"]], seen, verdicts, claims).run()

    def _drive(self, x, name):
        case = self.c.cases[x["case"]]
        roles = self.pre["roles"]
        setup = {**{r: (roles[r]["provider"], roles[r]["effort"]) for r in roles}, "status": self.pre["status"]}
        folder = harness.new_folder(os.path.join(self.ledger.folder, "data"), "case")
        clients = {pid: self.client(providers.spec(pid), folder + "-schema") for pid in {setup["main"][0], setup["sub"][0]}}
        banned = [p["canary"] for k, p in self.c.people.items() if k != case["person"]]
        wire = driver.Tap(name, clients, self.limits, banned)
        seen = driver.run_case(case, self.c.people[case["person"]], folder, wire, setup, x["arm"], x["depth"], deadline=self.cfg["case_minutes"] * 60)
        shutil.rmtree(folder, ignore_errors=True)               # the disposable profile of this case
        return seen

    # ------------------------------------------------------------------ the result
    def scored(self, x, seen, load):
        """One case as plain data for the report."""
        given = self._inputs(seen)
        reviews = {i["id"]: load(f"input:{x['id']}:{i['id']}") for i in given}
        skipped = [{"id": i["id"], "kind": i["kind"]} for i in given if reviews[i["id"]] is None and not looked_at(self.cfg, self.planned, x, i["id"])]
        verdicts, claims, second, defects = {}, {}, {}, {}
        for s in seen["steps"]:
            graded = load(f"output:{x['id']}:{s['id']}")
            if graded and "verdicts" in graded:
                verdicts.update(graded["verdicts"])
                defects.update(graded["defects"])
                if graded["claims"] is not None:
                    claims[s["id"]] = graded["claims"]
                again = load(f"second:{x['id']}:{s['id']}")
                if again:
                    second[s["id"]] = review.agreement(graded, again)
        r = self._reader(x, seen, verdicts, claims)
        case, says = self.c.cases[x["case"]], [s for s in seen["steps"] if s["do"] == "say"]
        blind = []
        for i in given:
            a = reviews[i["id"]]
            if a and not a["problem"] and not a.get("defect"):
                step = i["id"].rsplit("." + i["kind"], 1)[0]
                facts = [f for f in r.key.get(step, {}).get("facts", ()) if any(g["available"] and g["id"] == f"{x['case']}.{step}.{f['id']}" for g in r.facts)]
                blind.append({"id": i["id"], "kind": i["kind"], "class": a["class"], "action": a["action"], "answer": a["answer"], "unknown": a["unknown"],
                              **({"facts": review.recovered(a, facts, i["texts"], r)} if i["kind"] == "request" else {}),
                              **({"choices": review.paths_offered(i, a["choices"])} if i["kind"] == "menu" else {})})
        calls = [k for k in seen["calls"] if k["outcome"] != "refused"]
        return {**x, "title": case["title"], "person": case["person"], "blocked": seen["blocked"], "declared": checks.declared(case, self.c.keys[x["case"]], x["arm"], x["depth"]), "rows": r.rows, "facts": r.facts,
                "excerpts": r.excerpts, "usage": r.usage, "gates": {g: v for g, v in r.gates.items() if v}, "gate_status": r.gate_status, "diagnosis": attribution.diagnose(r),
                "claims": [{"step": k, **v} for k, found in claims.items() for v in found], "verdicts": verdicts, "defects": defects, "blind": blind, "skipped": skipped, "second": second,
                "selections": [{"step": s["id"], "calls": len(m), "seconds": round(sum(q["took"] for q in m), 3), "tokens": (s["trace"].get("selection") or {}).get("tokens", 0),
                                "stopped": (s["trace"].get("selection") or {}).get("stopped", ""), "late": any(q.get("late") for q in m)} for s in says for m in [s["trace"].get("menus", [])] if m],
                "reviews": sum(len(s.get("reviews", ())) for s in seen["steps"]), "calls": len(calls), "reply_seconds": [round(s["seconds"], 3) for s in says],
                "save_seconds": [round(sum(k["service"] for k in calls if k["id"] in s["calls"]), 3) for s in seen["steps"] if s["do"] == "end"],
                "story": _story(r, seen)}

    @staticmethod
    def _inputs(seen):
        try:
            return [] if seen["breaches"] else review.inputs(seen)
        except review.Closed:
            return []

    def used(self):
        """What the evaluator and the agents cost so far, also in a run that isn't finished."""
        jobs = [r for x in self.planned if (seen := self.ledger.load("case:" + x["id"])) for i in self._reviews_of(x, seen) if (r := self.ledger.load(i))]
        agents = [] if self.mode == "rejudge" else [k for x in self.planned for k in (self.ledger.load("case:" + x["id"]) or {"calls": []})["calls"] if k["outcome"] != "refused"]
        whole = sorted(self.planned, key=lambda x: x["id"]) == sorted(instances("standard", self.c.cases), key=lambda x: x["id"]) if not self.c.sealed else False
        return usage.summary(self.ledger.spent(), agents, {"calls": self.cfg["evaluator_calls"], "tokens": self.cfg["evaluator_tokens"]}, len(self.planned) if whole else 0,
                             sum(bool(r.get("reused")) for r in jobs), sum(v.get("by") == "python" for r in jobs for v in (r.get("verdicts") or {}).values()))

    def _reviews_of(self, x, seen):
        if seen is None:
            return []
        return [f"input:{x['id']}:{i['id']}" for i in self._inputs(seen)] + [f"{k}:{x['id']}:{s['id']}" for s in seen["steps"] for k in ("output", "second")]

    def result(self):
        load, out = self.ledger.load, []
        for x in self.planned:
            seen = load("case:" + x["id"])
            if seen is not None:
                out.append(self.scored(x, seen, load))
        missing = [x["id"] for x in self.planned if load("case:" + x["id"]) is None]
        if missing and not self.problems:
            self.problems.append("Some cases were not run: " + ", ".join(missing))
        calls = [k for x in self.planned for k in (load("case:" + x["id"]) or {"calls": []})["calls"]] + [k for a in self.audits for k in a["calls"]] + [
            k for x in self.planned for i in self._reviews_of(x, load("case:" + x["id"])) for k in (load(i) or {"calls": []})["calls"]]
        limits = next((load("case:" + x["id"])["limits"] for x in self.planned if (load("case:" + x["id"]) or {}).get("limits")), {})
        sends = self.ledger.sends()
        return {"format": FORMAT, "test": TEST, "version": VERSION, "run": self.id, "parent": self.parent, "mode": self.mode, "profile": self.cfg["profile"], "sealed": self.c.sealed, "command": self.command,
                "started": self.ledger.plan()["started"], "seconds": round(self._elapsed(), 1), "hashes": self.hashes(), "commit": base._git(), "roles": {k: _named(v, v["provider"], calls) for k, v in self.pre["roles"].items()}, "evaluator": _named(self.pre["evaluator"], review.EVALUATOR, calls),
                "limits": {k: v for k, v in self.cfg.items() if isinstance(v, int)}, "app_limits": limits, "planned": self.planned, "missing": missing, "final": not self.paused and (not missing or any(a["misses"] and not a["problem"] for a in self.audits)), "forecast": self.forecast, "calibration": self.audits,
                "problems": self.problems, "cases": out, "attempts": _attempts(sends, calls), "review": "full" if self.cfg["full"] else "efficient", "usage": self.used()}


def _named(who, provider, calls):
    """Whom was asked for and, apart from that, what the client said had answered."""
    told = {m for k in calls if k["provider"] == provider and k.get("usage") for m in k["usage"]["reported_models"]}
    return {**who, "reported_model": ", ".join(sorted(told)) or "not reported"}


def _attempts(sends, calls):
    """What was called: by kind, with the outcomes; the time in the queue apart from the provider's; usage only where it was reported."""
    out = {}
    for r in sends:
        row = out.setdefault(r["purpose"], {"calls": 0, "outcomes": {}, "queue": 0.0, "service": 0.0, "usage": {}, "without_usage": 0})
        row["calls"] += 1
        row["outcomes"][r["outcome"]] = row["outcomes"].get(r["outcome"], 0) + 1
    for k in calls:
        row = out.get(k["purpose"])
        if row and k["outcome"] != "refused":
            row["queue"], row["service"] = round(row["queue"] + k["queue"], 3), round(row["service"] + k["service"], 3)
            for name, n in (k.get("usage") or {}).items():
                if isinstance(n, (int, float)):
                    row["usage"][name] = row["usage"].get(name, 0) + n
            row["without_usage"] += not k.get("usage")
    return out


def _story(r, seen):
    """What the report shows of each step: the message, what was offered, chosen and sent, the reply, and what was kept."""
    out = []
    for s in seen["steps"]:
        row = {"id": s["id"], "do": s["do"]}
        if s["do"] == "say":
            back, stored = {**r.keys, **{v: k for k, v in r.saved_ever.items()}}, s["after"]["observations"]
            names = {i: c["name"] for i, c in s["after"]["contexts"].items()}
            sent = [x.split(":", 1)[1].split("@")[0] for x in s["refs"] if x.startswith("entry:") and x not in s["before"]]
            row.update(message=s["message"], sections=[names.get(i, "?") for i in s["included"]], reasons={names.get(i, "?"): w for i, w in s["trace"].get("reasons", {}).items()},
                       chosen=[names.get(i, "?") for i in (s["trace"].get("selection") or {}).get("ids", ())], menus=[sorted(c["name"] for g in json.loads(m["text"])["menu"].values() for c in g.values())
                                                                                                                     for m in s["trace"].get("menus", [])],
                       sent=[[back.get(i, "overview" if i.startswith("overview-") else "note"), stored[i]["text"] if i in stored else ""] for i in sent], earlier=len(s["before"]), removed=sorted({k for k in s["closed"] if any(r.ids.get(k, "\0") in b for b in s["before"])}),
                       reply=s["reply"], error=s["reply_error"], expected=[f["say"] for f in r.key.get(s["id"], {}).get("facts", ())], action=r.key.get(s["id"], {}).get("action", ""), reviews=s["reviews"])
        elif s["do"] == "end":
            row.update(kept=[[o["text"], (s["after"]["observations"].get(o["id"] or "") or {}).get("event_date") or "", o.get("action") or "create"] for o in s["observations"]], left_out=s["left_out"],
                       failed=s["failed"], structure=s.get("structure"), overviews=[w["text"] for w in s["overviews"]], reviews=s["reviews"],
                       feelings=[[f["fields"].get("emotions"), f["fields"].get("day")] for f in s["feelings"] if f["source"] == "conversation"])
            if row["structure"] and "parts" in row["structure"]:
                row["structure"] = {"result": row["structure"]["result"], "parts": [{"name": p["name"], "about": p["about"], "notes": len(p["notes"])} for p in row["structure"]["parts"]]}
        out.append(row)
    return out


# ---------------------------------------------------------------- picking a run up again, and judging it anew

def _cases_of(plan, folder=corpus.HERE):
    return corpus.load(folder, holdout=plan["sealed"])


def resume(run_id, work=WORK, limits=None, **kw):
    """`limits`: raised ones; everything else has to be as it was."""
    plan = Ledger(work, run_id).plan()
    if plan["state"] == "finished":
        raise ConfigError("this run is finished")
    return Run(_cases_of(plan), raised(plan["config"], limits), plan["planned"], plan["mode"], plan["twice"], plan["parent"], run_id, work, **kw)


def rejudge(cfg, run_id, twice=False, work=WORK, only=(), **kw):
    """A new run over the recorded cases of another one, or `only` some of them. It calls the evaluator only."""
    old = Ledger(work, run_id)
    plan = old.plan()
    c = _cases_of(plan)
    if plan["hashes"]["corpus"] != c.digest:
        raise ConfigError("the people, scripts or answer key changed since that run; its answers can't be judged with the new ones")
    done = [x for x in plan["planned"] if (seen := old.load("case:" + x["id"])) and seen["steps"] and (not only or x["case"] in only)]
    if not done:
        raise ConfigError("that run has no recorded case")
    run = Run(c, {**cfg, "profile": plan["profile"]}, done, "rejudge", twice, run_id, None, work, **kw)
    run.ledger.create(run.plan())
    for x in done:
        run.ledger.save("case:" + x["id"], old.load("case:" + x["id"]))
    return Run(c, run.cfg, done, "rejudge", twice, run_id, run.id, work, **kw)


__all__ = ["Run", "Ledger", "ConfigError", "write_json", "scoring"]
