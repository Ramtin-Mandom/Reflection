"""Plans a run, carries it out within its limits, and can pick it up again.

A run has a folder under `deep_test_work/runs/`: `run.json` (what was planned and with which settings), one file per
finished job in `jobs/`, and `sends.jsonl`, a line before and after every provider call. A job file is written in one
step, so after a crash a job is either complete or absent. An absent job starts again as a new isolated attempt; a call
that was sent and never answered is counted as unknown and never sent again on its own.

Threads: the caller's thread coordinates. Each case runs on one worker that owns its controller. Judges have their own
workers. All of them ask `Limits` for a slot right before a call and give it back right after.
"""
import copy
import hashlib
import json
import os
import subprocess
import threading
import time
import tomllib
import uuid
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import datetime

from app import providers, recall
from app.cancel import CancelToken, Cancelled
from app import remote_request, retrieval
from evaluations.personal_model import attribution, checks, checks_v2, checks_v21, checks_v22, checks_v23, claims, clock, contracts, corpus, corpus_v2, corpus_v21, corpus_v22, corpus_v23, efficiency, harness, integrity, judge, scoring, stages

FORMAT = 1
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
WORK = os.path.join(ROOT, "deep_test_work")
REPORTS = os.path.join(ROOT, "deep_test_report", "personal_model")
SECONDS = {"tagging": 8, "routing": 8, "main": 12, "end": 14, "judge": 16}         # planning values, not measurements


METHODS = {"v1": checks, "v2": checks_v2, "v2.1": checks_v21, "v2.2": checks_v22, "v2.3": checks_v23}
JUDGED_ANEW = {"v2.1": "v2", "v2.3": "v2.2"}                # whose recorded answers a version can judge as well
STRATEGIES = retrieval.STRATEGIES
OWN_WAY = retrieval.Config().strategy                       # how the app itself chooses sections


class ConfigError(ValueError):
    pass


# ---------------------------------------------------------------- settings

def load_config(profile, overrides=None, setup_path=None, path=None):
    """Base < profile < command line, plus the local file that allows live destinations. JSON-ready."""
    with open(path or os.path.join(HERE, "config.toml"), "rb") as f:
        raw = tomllib.load(f)
    if profile not in corpus_v23.PROFILES:
        raise ConfigError(f"unknown profile {profile}")
    cfg = {**raw["base"], **raw["profile"].get(profile, {})}
    for k, v in (overrides or {}).items():
        if v is None:
            continue
        if k not in cfg or type(v) is not type(cfg[k]):
            raise ConfigError(f"unknown setting or wrong type: {k}")
        cfg[k] = v
    if any(isinstance(cfg[k], bool) or cfg[k] < 1 for k in cfg if isinstance(raw["base"].get(k), int) and k != "seed"):
        raise ConfigError("limits must be at least 1")
    local, setup_path = {}, setup_path or os.path.join(WORK, "live.toml")
    if os.path.exists(setup_path):
        with open(setup_path, "rb") as f:
            local = tomllib.load(f)
    unknown = set(local) - {"roles", "evaluator", "accounts", "capacity_confirmed", "requests_per_minute"}
    if unknown:
        raise ConfigError(f"unknown entries in the local setup: {', '.join(sorted(unknown))}")
    cfg.update(profile=profile, roles=local.get("roles", {}), accounts=local.get("accounts", {}),
               capacity_confirmed=local.get("capacity_confirmed", False) is True,
               requests_per_minute=local.get("requests_per_minute", {}),
               evaluator={**raw["evaluator"], **{k: v for k, v in local.get("evaluator", {}).items()
                                                 if k in ("invocation_id", "verified_by")}},
               repeat_judgments=raw["reliability"]["repeat_judgments"], experiments=raw["experiment"])
    return cfg


def forecast(c, ids, replicates=1, audits=0, judged=False):
    """Calls expected before the run, and the most there can be without retries or split judge requests. `judged`: recorded answers are judged
    again and the app isn't called."""
    n = corpus.counts(c, ids)
    turns, ends, cases = (n[k] * replicates for k in ("turns", "automatic_closes", "cases"))
    routes, jobs, judges = -(-turns // 10), -(-ends * 7 // 2), cases + audits + 2
    seconds = (turns + routes) * SECONDS["tagging"] + turns * SECONDS["main"] + jobs * SECONDS["end"] + judges * SECONDS["judge"]
    if judged:
        return {**{k: v * replicates for k, v in n.items()}, "expected": judges, "upper": judges, "provider_seconds": judges * SECONDS["judge"]}
    return {**{k: v * replicates for k, v in n.items()}, "expected": 2 * turns + routes + jobs + judges,
            "upper": 3 * turns + 5 * ends + judges, "provider_seconds": seconds}


# ---------------------------------------------------------------- limits at the moment of sending

class Limits:
    """Slots for provider calls, first come first served among the calls that could start. `hold` gives the call's ID. `accounts`: provider ID ->
    account name. `note(kind, **fields)`: called before and after each call. A call that waits holds nothing."""

    def __init__(self, cfg, accounts, total=None, note=None, used=0, now=time.monotonic):
        self.cfg, self.accounts, self.note, self.now = cfg, accounts, note or (lambda *a, **k: None), now
        self.total = total or cfg["total_calls"]
        self.per_account = {a: cfg["account_calls"] for a in set(accounts.values())}
        self.used, self.closed, self.running, self.queue, self.throttles = used, False, [], [], 0
        self.recent = {a: deque() for a in self.per_account}
        self.peak = 0
        self._changed = threading.Condition()

    def _fits(self, me):
        account, case, purpose = me["account"], me["case"], me["purpose"]
        n = lambda key, value: sum(r[key] == value for r in self.running)  # noqa: E731
        if len(self.running) >= self.total or n("account", account) >= self.per_account[account] \
                or n("case", case) >= self.cfg["controller_calls"] \
                or purpose == "judge" and n("purpose", "judge") >= self.cfg["judge_calls"]:
            return False
        rate, recent = self.cfg["requests_per_minute"].get(account), self.recent[account]
        while recent and self.now() - recent[0] >= 60:
            recent.popleft()
        return not rate or len(recent) < rate

    @contextmanager
    def hold(self, provider_id, case, token, purpose=""):
        me = {"id": uuid.uuid4().hex, "account": self.accounts[provider_id], "case": case, "purpose": purpose}
        with self._changed:
            self.queue.append(me)
            try:
                while True:
                    if self.closed or token is not None and token.cancelled:
                        raise Cancelled()
                    if self.used >= self.cfg["max_attempts"]:
                        raise harness.BudgetExhausted()
                    if next((q for q in self.queue if self._fits(q)), None) is me:
                        break
                    self._changed.wait(0.1)
                self.used += 1
                self.running.append(me)
                self.recent[me["account"]].append(self.now())
                self.peak = max(self.peak, len(self.running))
            finally:
                self.queue.remove(me)
                self._changed.notify_all()
        try:
            self.note("sent", attempt=me["id"], case=case, purpose=purpose, provider=provider_id)
            try:
                yield me["id"]
            except BaseException as e:
                self.note("ended", attempt=me["id"], outcome=getattr(e, "code", type(e).__name__.lower()))
                raise
            self.note("ended", attempt=me["id"], outcome="answered")
        finally:
            with self._changed:
                self.running.remove(me)
                self._changed.notify_all()

    def throttled(self, provider_id):
        with self._changed:
            a = self.accounts[provider_id]
            self.per_account[a] = max(1, self.per_account[a] - 1)
            self.throttles += 1

    def close(self):
        with self._changed:
            self.closed = True
            self._changed.notify_all()


# ---------------------------------------------------------------- files of a run

class FileLock:
    """An exclusive lock of the operating system. It ends with the process, whatever happens to it."""

    def __init__(self, path, wait=0.0):
        self.path, self.wait, self.f = path, wait, None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.f = open(self.path, "a+b")
        until = time.monotonic() + self.wait
        while True:
            try:
                self.f.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.monotonic() >= until:
                    self.f.close()
                    raise TimeoutError(f"{os.path.basename(self.path)} is in use") from None
                time.sleep(0.05)

    def __exit__(self, *exc):
        if os.name == "nt":
            import msvcrt
            self.f.seek(0)
            msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
        self.f.close()


def write_json(path, data):
    tmp = f"{path}.{uuid.uuid4().hex[:8]}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class Ledger:
    """What is kept of a run while it lasts."""

    def __init__(self, work, run_id):
        if str(uuid.UUID(run_id)) != run_id:
            raise ConfigError("a run ID is needed")
        self.folder = os.path.join(work, "runs", run_id)
        self.lock = threading.Lock()

    def create(self, plan):
        os.makedirs(os.path.join(self.folder, "jobs"))
        write_json(os.path.join(self.folder, "run.json"), plan)

    def plan(self):
        try:
            with open(os.path.join(self.folder, "run.json"), encoding="utf-8") as f:
                return json.load(f)
        except OSError:
            raise ConfigError("there is no such run") from None

    def update(self, **fields):
        write_json(os.path.join(self.folder, "run.json"), {**self.plan(), **fields})

    def _job(self, name):
        return os.path.join(self.folder, "jobs", name.replace("#", "_r").replace("@", "_a").replace(":", "_") + ".json")

    def save(self, name, data):
        with self.lock:
            write_json(self._job(name), data)

    def load(self, name):
        try:
            with open(self._job(name), encoding="utf-8") as f:
                return json.load(f)
        except OSError:
            return None

    def note(self, kind, **fields):
        with self.lock, open(os.path.join(self.folder, "sends.jsonl"), "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"kind": kind, "at": round(time.time(), 3), **fields}) + "\n")
            f.flush()

    def sends(self):
        """Every call that was started: {"attempt", "case", "purpose", "provider", "outcome"}; "unknown" when nothing
        came back before the process ended."""
        rows = {}
        try:
            with open(os.path.join(self.folder, "sends.jsonl"), encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue                                # the line that was being written during a crash
                    if r["kind"] == "sent":
                        rows[r["attempt"]] = {k: r[k] for k in ("attempt", "case", "purpose", "provider")} | {"outcome": "unknown"}
                    elif r["attempt"] in rows:
                        rows[r["attempt"]]["outcome"] = r["outcome"]
        except OSError:
            pass
        return list(rows.values())


# ---------------------------------------------------------------- identity of a run

def app_hash():
    h = hashlib.sha256()
    for folder in (os.path.join(ROOT, "app"), HERE):
        for name in sorted(n for n in os.listdir(folder) if n.endswith(".py")):
            with open(os.path.join(folder, name), "rb") as f:
                h.update(name.encode() + f.read().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def _git():
    try:
        out = [subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, timeout=10,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
               for a in (("rev-parse", "--short", "HEAD"), ("status", "--porcelain"))]
        return (out[0] or "unknown") + (" with uncommitted changes" if out[1] else "")
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def input_digest(c):
    """The people and scripts without the answer key: what a recorded answer depends on."""
    return hashlib.sha256(json.dumps([c.personas, c.cases], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def instances(cfg, ids, replicates, experiment):
    """[{"id", "case", "replicate", "arm"}] in a fixed order."""
    out = []
    for r in range(1, replicates + 1):
        for i in ids:
            for arm in (("base", "changed") if experiment else ("",)):
                name = i + (f"#{r}" if replicates > 1 else "") + (f"@{arm}" if arm else "")
                out.append({"id": name, "case": i, "replicate": r, "arm": arm})
    return out


class NoMemory:
    """The sub-agent of an experiment without memory: it never matches a section, so no background is chosen."""

    def __init__(self, inner):
        self.inner, self.spec = inner, inner.spec

    def check(self):
        return self.inner.check()

    def send(self, *, schema, **kw):
        if harness.purpose_of(schema) == "tagging":
            return providers.RemoteResult({"tags": []}, kw["conversation_id"])
        return self.inner.send(schema=schema, **kw)


# ---------------------------------------------------------------- preflight

def real_client(spec, folder):
    """The app's own adapter. Codex writes its answer format to a file, so every case gets its own folder for it."""
    return providers.ClaudeAdapter(spec) if spec.client == "claude" else providers.CodexAdapter(spec, schema_dir=folder)


def preflight(cfg, need_app=True, client=real_client, bind=judge.bind):
    """{"problems", "status", "roles", "accounts", "evaluator", "judge"}. Asks the installed clients what they offer;
    sends nothing."""
    out = {"problems": [], "status": {}, "roles": {}, "accounts": {}, "judge": None}
    if need_app:
        for role in ("main", "sub"):
            r = cfg["roles"].get(role) or {}
            spec = providers.spec(r.get("provider", ""))
            if spec is None:
                out["problems"].append(f"The local setup doesn't allow a provider for the {role} agent (roles.{role}).")
                continue
            effort = r.get("effort") or spec.default_effort
            if spec.id not in out["status"]:
                out["status"][spec.id] = client(spec, None).check()
            status = out["status"][spec.id]
            if not status.ok:
                out["problems"].append(f"{spec.label}: {status.reason}")
            elif effort not in (status.efforts or spec.efforts):
                out["problems"].append(f"{spec.label} doesn't offer {effort} reasoning.")
            out["roles"][role] = {"provider": spec.id, "model": spec.model, "effort": effort, "client_version": status.version or "unknown"}
            out["accounts"][spec.id] = cfg["accounts"].get(spec.client, spec.client)
    out["judge"], out["evaluator"] = bind(cfg["evaluator"])
    if out["evaluator"]["problem"]:
        out["problems"].append("Evaluator: " + out["evaluator"]["problem"])
    out["accounts"][judge.EVALUATOR] = cfg["accounts"].get("codex", "codex")
    return out


# ---------------------------------------------------------------- one run

class Run:
    """`mode`: live, contracts, rejudge or replay. `client`, `bind`, `now` and `say` are replaced in tests."""

    def __init__(self, c, cfg, ids, mode="live", experiment=None, parent=None, run_id=None, work=WORK, command="",
                 client=real_client, bind=judge.bind, now=time.monotonic, say=print, contract_ids=None, retrieval=None):
        if cfg["profile"] not in c.profiles:
            raise ConfigError(f"version {c.version} of the benchmark has no profile {cfg['profile']}")
        if retrieval and retrieval not in STRATEGIES:
            raise ConfigError(f"unknown way to choose sections: {retrieval}")
        self.method, self.retrieval, self.rubric = METHODS[c.version], retrieval or OWN_WAY, judge.RUBRICS[c.version]
        self.zone = clock.OFFSET if c.zone else None
        self.c, self.cfg, self.ids, self.mode, self.parent, self.work = c, cfg, ids, mode, parent, work
        self.experiment, self.command = experiment, harness.scrub(command)
        self.client, self.bind, self.now, self.say = client, bind, now, say
        self.contract_ids = c.profiles[cfg["profile"]]["contracts"] if contract_ids is None else contract_ids
        self.replicates = c.profiles[cfg["profile"]]["replicates"]
        if experiment and self.replicates > 1:
            raise ConfigError("an experiment can't be combined with the reliability profile")
        self.instances = instances(cfg, ids, self.replicates, experiment)
        self.id, self.resumed = run_id or str(uuid.uuid4()), run_id is not None
        self.ledger = Ledger(work, self.id)
        self.stop, self.token, self.limits = threading.Event(), CancelToken(), None
        self.problems, self.warnings, self.audits, self.repeats = [], [], [], {}
        self.done, self.reused, self.began = {}, set(), None

    # ------------------------------------------------------------------ settings that must match
    def hashes(self):
        cfg = {k: v for k, v in self.cfg.items() if k != "experiments"}
        return {"app": app_hash(), "corpus": self.c.digest, "input": input_digest(self.c), "rubric": judge.rubric_hash(self.rubric),
                "config": hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()}

    def plan(self):
        return {"format": FORMAT, "run": self.id, "parent": self.parent, "mode": self.mode, "profile": self.cfg["profile"],
                "experiment": self.experiment, "ids": self.ids, "contracts": self.contract_ids, "config": self.cfg,
                "benchmark": self.c.version, "retrieval": self.retrieval, "hashes": self.hashes(), "started": datetime.now().astimezone().isoformat(timespec="seconds"),
                "command": self.command, "state": "running", "elapsed": 0}

    def _setup(self, arm):
        roles, wrap = copy.deepcopy(self.pre["roles"]), False
        if arm == "changed":
            factor, value = (self.cfg["experiments"][self.experiment][k] for k in ("factor", "value"))
            if factor == "memory":
                wrap = value == "off"
            else:
                _, role, field = factor.split(".")
                roles[role][field] = value
        return {**{r: (roles[r]["provider"], roles[r]["effort"]) for r in roles}, "status": self.pre["status"], "retrieval": self.retrieval}, wrap

    # ------------------------------------------------------------------ the run
    def execute(self):
        """Carries out what isn't done yet and returns the result for `reporting`."""
        if self.resumed:
            plan = self.ledger.plan()
            self.before = plan["elapsed"]
        else:
            self.ledger.create(self.plan())
            self.before = 0
        self.began = self.now()
        live = self.mode in ("live", "rejudge")
        need_app = self.mode == "live"
        self.pre = preflight(self.cfg, need_app, self.client, self.bind) if live else {
            "problems": [], "roles": {}, "accounts": {}, "evaluator": judge.bind({**self.cfg["evaluator"], "invocation_id": ""})[1]}
        self.pre["evaluator"].update(rubric=self.rubric, rubric_hash=judge.rubric_hash(self.rubric))
        self.problems += self.pre["problems"]
        if self.experiment:
            self._check_experiment()
        audits = self._audit_jobs()
        self.forecast = forecast(self.c, self.ids if live else [], len(self.instances) // max(len(self.ids), 1), len(audits), judged=self.mode == "rejudge") if live else None
        if need_app and self.forecast["expected"] > self.cfg["max_attempts"]:
            self.problems.append(f"The forecast of {self.forecast['expected']} calls doesn't fit the ceiling of {self.cfg['max_attempts']} "
                                 "(--max-attempts).")
        lock = None
        if live and not self.problems:
            try:
                lock = FileLock(os.path.join(self.work, "live.lock")).__enter__()
            except TimeoutError:
                self.problems.append("Another live run is using the same accounts.")
        try:
            with clock.pinned(self.c.clock, self.zone):
                if self.mode in ("live", "contracts"):
                    self._contracts()
                if self.mode == "replay":
                    self._replay()
                elif live and not self.problems:
                    self._live(audits)
        finally:
            if lock:
                lock.__exit__()
        return self._result()

    def _check_experiment(self):
        x = self.cfg["experiments"].get(self.experiment)
        if not x:
            raise ConfigError(f"unknown experiment {self.experiment}")
        f = x["factor"].split(".")
        if x["factor"] != "memory" and not (len(f) == 3 and f[0] == "roles" and f[1] in ("main", "sub") and f[2] in ("provider", "effort")):
            raise ConfigError(f"the factor {x['factor']} can't be varied")
        if f[-1] == "provider" and x["value"] not in self.pre["status"]:
            self.problems.append(f"The local setup doesn't allow {x['value']}, which the experiment needs.")
        if len(f) == 3 and f[1] in self.pre["roles"] and self.pre["roles"][f[1]][f[2]] == x["value"]:
            self.problems.append("Both arms of the experiment would be the same.")

    def _contracts(self):
        for cid in self.contract_ids:
            found = self.ledger.load(cid)
            if found is None:
                found = contracts.run(cid, os.path.join(self.ledger.folder, "data"), self.c)
                self.ledger.save(cid, found)
            self.done[cid] = found
        self.say(f"{len(self.contract_ids)} local contract cases finished")

    def _audit_jobs(self):
        if self.cfg["profile"] != "reliability":            # every answer judged a second time, blind, when that was asked for
            return [f"repeat:{i['id']}" for i in self.instances] if self.cfg.get("judge_twice") else []
        packets = [p["id"] for p in self.c.packets if p["use"] == "holdout"]
        return [f"packet:{p}:{n}" for p in packets for n in (1, 2)] + [
            f"repeat:{i['id']}" for i in self.instances if i["case"] in self.cfg["repeat_judgments"] and i["replicate"] == 1]

    def _judge(self, name):
        folder, client = harness.new_folder(os.path.join(self.ledger.folder, "data"), "judge"), self.pre["judge"]
        if isinstance(client, providers.CodexAdapter):          # two judges never write the same format file
            client = copy.copy(client)
            client.schema_dir = folder + "-schema"
        wire = harness.Wire(name, {judge.EVALUATOR: client}, self.limits, purposes=judge.PURPOSES)
        return wire, judge.Judge(wire, folder, self.cfg["evaluator"]["reasoning"], self.token, self.rubric)

    def _packet(self, packet, name):
        done = self.ledger.load(name)
        if done is None or done["problem"]:
            wire, j = self._judge(name)
            answer = j.ask(judge.packet_request(packet, self.c.clock[:10]))
            done = {**judge.audit(packet, answer["verdicts"]), "problem": answer["problem"], "defects": answer["defects"],
                    "calls": wire.calls}
            self.ledger.save(name, done)
        else:
            self.reused.add(name)
        return done

    def _total(self):
        accounts = [self.pre["accounts"][k] for k in self.pre["accounts"]]
        shared = len(set(accounts)) == 1
        return self.cfg["unknown_total_calls"] if shared or not self.cfg["capacity_confirmed"] else self.cfg["total_calls"]

    def _live(self, audits):
        self.limits = Limits(self.cfg, self.pre["accounts"], min(self._total(), self.cfg["total_calls"]), self.ledger.note,
                             used=len(self.ledger.sends()), now=self.now)
        f = self.forecast
        self.say(f"Run {self.id}: {f['cases']} cases, {f['turns']} messages, about {f['expected']} calls (at most {f['upper']} "
                 f"before retries), {self.limits.total} at once, roughly {f['provider_seconds'] / self.limits.total / 0.75 / 60:.0f} minutes")
        cases = ThreadPoolExecutor(self.cfg["case_workers"], thread_name_prefix="case")
        judges = ThreadPoolExecutor(self.cfg["judge_calls"], thread_name_prefix="judge")
        try:
            gold = [p for p in self.c.packets if p["use"] == "calibration"]
            running = {judges.submit(self._packet, p, f"packet:{p['id']}") for p in gold}
            self._watch(running, lambda f: self.audits.append(f.result()))
            self.audits.sort(key=lambda a: a["packet"])
            if self.stop.is_set() or not judge.calibrated(self.audits):
                self.problems.append("The evaluator could not be reached." if any(a["problem"] for a in self.audits) else
                                     "The evaluator didn't reproduce the reviewed calibration answers.")
                return
            running = {cases.submit(self._case, i): ("case", i) for i in self.instances}
            packets = {p["id"]: p for p in self.c.packets}
            running |= {judges.submit(self._packet, packets[a.split(":")[1]], a): ("audit", a) for a in audits if a.startswith("packet:")}
            more = {}

            def finished(f):
                kind, what = running.get(f) or more.get(f)
                if kind == "case":
                    seen = f.result()
                    if seen["blocked"] is None:
                        new = judges.submit(self._judge_case, what, seen)
                        more[new] = ("judge", what)
                        return [new]
                elif kind == "judge":
                    self.say(f"{len(self.repeats) + sum(k[0] == 'judge' for k in more.values())} judged, last {what['id']}")
                    if f"repeat:{what['id']}" in audits and not f.result()["problem"]:
                        new = judges.submit(self._judge_case, what, self.ledger.load("case:" + what["id"]), "repeat:")
                        more[new] = ("repeat", what)
                        return [new]
                elif kind == "repeat":
                    self.repeats[what["id"]] = f.result()
                elif kind == "audit":
                    self.audits.append(f.result())
                return []
            self._watch(set(running), finished)
        finally:
            cases.shutdown(wait=True, cancel_futures=True)
            judges.shutdown(wait=True, cancel_futures=True)

    def _watch(self, running, finished):
        """Waits for jobs and the ones they start, and ends the run at its limit or on Ctrl+C."""
        warned, limit = False, self.cfg["wall_minutes"] * 60
        while running:
            try:
                done, running = wait(running, timeout=0.2, return_when=FIRST_COMPLETED)
                for f in done:
                    if not f.cancelled():
                        running |= set(finished(f) or ())
                spent = self.before + self.now() - self.began
                if spent > self.cfg["warn_minutes"] * 60 and not warned:
                    warned = True
                    self.warnings.append(f"The run took longer than {self.cfg['warn_minutes']} minutes.")
                if spent > limit and not self.stop.is_set():
                    self.problems.append(f"The limit of {self.cfg['wall_minutes']} minutes was reached.")
                    self._end(running)
            except KeyboardInterrupt:
                if self.stop.is_set():
                    raise
                self.problems.append("The run was stopped by the user.")
                self._end(running)

    def _end(self, running):
        """Nothing new starts. What is on its way gets a short time, then it is cancelled."""
        self.limits.close()
        for f in running:
            f.cancel()
        until = time.monotonic() + self.cfg["drain_seconds"]
        while time.monotonic() < until and any(not f.done() for f in running):
            time.sleep(0.05)
        self.stop.set()
        self.token.cancel()

    # ------------------------------------------------------------------ one job
    def _case(self, inst):
        name = "case:" + inst["id"]
        seen = self.ledger.load(name)
        if seen is not None and seen["blocked"] is None:
            self.reused.add(name)
            return seen
        case = self.c.cases[inst["case"]]
        person = self.c.personas[case["persona"]]
        folder = harness.new_folder(os.path.join(self.ledger.folder, "data"), inst["id"].replace("#", "_").replace("@", "_"))
        setup, no_memory = self._setup(inst["arm"])
        clients = {pid: self.client(providers.spec(pid), folder + "-schema") for pid in {setup["main"][0], setup["sub"][0]}}
        if no_memory:
            pid = setup["sub"][0]
            clients[pid] = NoMemory(clients[pid])
        banned = [p["profile"]["canary"] for k, p in self.c.personas.items() if k != case["persona"]]
        wire = harness.Wire(inst["id"], clients, self.limits, banned)
        seen = harness.run_case(case, person, folder, wire, setup, self.stop, self.cfg["case_minutes"] * 60)
        self.ledger.save(name, seen)
        self.say(f"{inst['id']} " + (f"stopped: {seen['blocked']['why']}" if seen["blocked"] else f"ran in {seen['seconds']:.0f} s"))
        return seen

    def _reader(self, inst, seen):
        """The plan of a case with everything filled in that needs no judge."""
        case, gold = self.c.cases[inst["case"]], self.c.oracle[inst["case"]]
        person, units_gates = self.c.personas[case["persona"]], self.method.plan(case, gold)
        r = self.method.Reader(case, gold, person, seen, *units_gates, self.c.clock[:10])
        r.run()
        return r

    def _questions(self, r):
        return self.method.questions(r.case, r.gold, r.person, r.seen, list(r.units.values()), self.c.clock[:10])

    def _judge_case(self, inst, seen, prefix="judge:"):
        name = prefix + inst["id"]
        done = self.ledger.load(name)
        if done is not None and not done["problem"]:
            self.reused.add(name)
            return done
        wire, j = self._judge(name)
        done = {**j.ask(self._questions(self._reader(inst, seen))), "calls": wire.calls}
        self.ledger.save(name, done)
        return done

    def _replay(self):
        for i in self.instances:
            if self.ledger.load("case:" + i["id"]) is None:
                self.warnings.append(f"{i['id']} has no recorded answer.")

    # ------------------------------------------------------------------ the result
    def _case_result(self, inst):
        """The scored case, its trace and its verdicts."""
        case, gold = self.c.cases[inst["case"]], self.c.oracle[inst["case"]]
        row = {"id": inst["id"], "case": inst["case"], "arm": inst["arm"], "replicate": inst["replicate"], "persona": case["persona"],
               "started": False, "blocked": None, "seconds": 0, "judge": ""}
        seen = self.ledger.load("case:" + inst["id"])
        if seen is None:
            units, gates = self.method.plan(case, gold)
            row.update(units=units, gates=gates, blocked={"kind": "skipped", "why": "never started"})
            return self._diagnosed(row), None
        row.update(started=seen["started"] or seen["blocked"] is not None, blocked=seen["blocked"], seconds=seen["seconds"])
        try:
            r = self._reader(inst, seen)
            answer = self.ledger.load("judge:" + inst["id"])
            questions = self._questions(r)
            if answer:
                self.method.apply_verdicts(r, answer["verdicts"])
                row["judge"] = answer["problem"] or (f"{len(answer['defects'])} unusable verdicts" if answer["defects"] else "")
            elif questions["criteria"] and not seen["blocked"]:
                row["judge"] = "not judged"
        except Exception as e:  # noqa: BLE001 - a fault of the checks must not look like a wrong answer
            units, gates = self.method.plan(case, gold)
            why = harness.scrub(f"{type(e).__name__}: {e}")[:300]
            return self._diagnosed({**row, "units": units, "gates": gates, "blocked": {"kind": "harness", "why": why}}), seen
        for u in r.units.values():
            if row["judge"] and not scoring.resolved(u) and u["why"] == "not run":
                u["why"] = "no usable verdict"
        return self._diagnosed({**row, "units": list(r.units.values()), "gates": list(r.gates.values())}, r, seen), seen

    def _diagnosed(self, row, reader=None, seen=None):
        """Version 2 also says, stage by stage, where things were found and where they got lost."""
        if self.c.version == "v1":
            return row
        row["stages"] = stages.case(reader, seen) if reader else {"turns": [], "learning": []}
        row["integrity"] = integrity.case(reader, seen) if reader else []
        row["evidence"] = efficiency.case(reader, seen) if reader else []
        row["findings"] = attribution.explain(row, reader, reader and reader.gold)
        return row

    def _result(self):
        cases, traces = [], {}
        with clock.pinned(self.c.clock, self.zone):
            for i in self.instances:
                row, seen = self._case_result(i)
                cases.append(row)
                traces[i["id"]] = seen
        local = []
        if self.mode != "rejudge":
            for cid in self.contract_ids:
                row = self.done.get(cid) or self.ledger.load(cid)
                if row is None:
                    units, gates = contracts.plan(cid)
                    row = {"id": cid, "persona": "local", "started": False, "units": units, "gates": gates, "seconds": 0,
                           "blocked": {"kind": "skipped", "why": "never started"}}
                local.append({**row, "case": cid, "arm": "", "replicate": 1, "judge": ""})
        attempts = self._attempts()
        elapsed = self.before + self.now() - self.began
        prints = self.hashes()
        roles = self.pre["roles"] or {r: {"provider": v.get("provider", ""), "effort": v.get("effort", "")}
                                      for r, v in self.cfg["roles"].items() if self.mode != "contracts"}
        result = {
            "format": FORMAT, "test": "personal_model", "run": self.id, "parent": self.parent, "mode": self.mode,
            "profile": self.cfg["profile"], "experiment": self.experiment, "command": self.command,
            "started": self.ledger.plan()["started"], "finished": datetime.now().astimezone().isoformat(timespec="seconds"),
            "elapsed": round(elapsed, 1), "problems": self.problems, "warnings": self.warnings, "forecast": self.forecast,
            "hashes": prints, "git": _git(), "roles": roles, "evaluator": _named(self.pre["evaluator"], attempts),
            "limits": {"total": self.limits.total if self.limits else 0, "peak": self.limits.peak if self.limits else 0,
                       "throttles": self.limits.throttles if self.limits else 0},
            "retrieval": {k: getattr(recall, k) for k in ("OVERVIEW_TOKENS", "RECENT_TOKENS", "RECENT_ENTRIES", "RECENT_DAYS",
                                                          "SMALL_HISTORY_TOKENS", "PAGE_TOKENS", "TOTAL_TOKENS", "WINDOW_TURNS")},
            "config": {k: v for k, v in self.cfg.items() if k not in ("experiments", "roles", "accounts")},
            "identity": {"profile": self.cfg["profile"], "mode": self.mode, "experiment": self.experiment, "cases": self.ids,
                         "contracts": [c["id"] for c in local], "corpus": prints["corpus"], "rubric": prints["rubric"],
                         "clock": self.c.clock, "replicates": self.replicates, "schema": list(harness.READY_SCHEMAS),
                         "roles": {r: [v["provider"], v["effort"]] for r, v in roles.items()},
                         "evaluator": [self.pre["evaluator"][k] for k in ("requested_model", "invocation_id", "reasoning")],
                         "format": FORMAT},
            "versions": self._versions(), "changes": self.c.changes if self.c.version != "v1" else [],
            "method_changes": getattr(self.c, "method", []),
            "calibration": [{k: v for k, v in a.items() if k != "calls"} for a in self.audits],
            "repeat": self._repeat(cases), "twice": self._twice(cases), "cases": cases, "contracts": local, "attempts": attempts}
        if self.c.version != "v1":                              # version 1 keeps the identity its earlier reports have
            result["identity"].update(benchmark=self.c.version, zone=self.c.zone)
        if self.retrieval != OWN_WAY:
            result["identity"]["retrieval"] = self.retrieval
        self.ledger.update(elapsed=result["elapsed"], state="measured")
        return result, traces

    def _versions(self):
        """What the figures depend on, by name. The hashes say the same exactly."""
        return {"benchmark": self.c.version, "people and scripts": f"{self.c.version} {self.c.digest[:12]}",
                "answer key": f"{self.c.version}, {len(self.c.changes)} expectations differ from version 1" if self.c.changes else self.c.version,
                "checks": self.method.__name__.rsplit(".", 1)[-1], "recall policy": checks.POLICY["version"], "evaluator's instruction": self.rubric,
                "main request": remote_request.HEADER_VERSION, "choice of sections": self.retrieval,
                "clock": f"{self.c.clock} {self.c.zone or 'in the zone of the computer'}", "app": self.hashes()["app"][:12]}

    def _attempts(self):
        """One row per provider call. Calls that no finished job accounts for come from the log of sent calls."""
        rows, names = [], [("case:" if k == "case" else k + ":") + i["id"] for i in self.instances for k in ("case", "judge", "repeat")]
        names += [f"packet:{p['id']}" for p in self.c.packets] + [a for a in self._audit_jobs() if a.startswith("packet:")]
        told = set()
        inherited = set(self.ledger.plan().get("inherited", ()))
        for n in dict.fromkeys(names):
            for c in (self.ledger.load(n) or {}).get("calls", ()):
                rows.append({"job": n, "id": c["id"], "purpose": c["purpose"], "attempt": c["attempt"], "provider": c["provider"],
                             "outcome": c["outcome"], "code": c["code"], "queue": c["queue"], "service": c["service"],
                             "usage": c.get("usage"), "reused": n in inherited})
                told.add(c.get("send"))
        for s in self.ledger.sends():
            if s["attempt"] not in told:
                rows.append({"job": s["case"], "id": s["attempt"], "purpose": s["purpose"], "attempt": 1, "provider": s["provider"],
                             "outcome": "unknown" if s["outcome"] == "unknown" else "discarded", "code": s["outcome"], "queue": 0,
                             "service": 0, "reused": False})
        return rows

    def _repeat(self, cases):
        """Agreement of the second blind judgment with the first: [equal, eligible]."""
        same = both = 0
        for c in cases:
            first, second = self.ledger.load("judge:" + c["id"]), self.repeats.get(c["id"])
            if first and second:
                shared = set(first["verdicts"]) & set(second["verdicts"])
                both += len(shared)
                same += sum(first["verdicts"][k]["label"] == second["verdicts"][k]["label"] for k in shared)
        return [same, both]

    def _twice(self, cases):
        """What the two judgments agree on, claim by claim (`claims.compare`), or None when nothing was judged twice."""
        first, second = {}, {}
        for c in cases:
            a, b = self.ledger.load("judge:" + c["id"]), self.repeats.get(c["id"])
            if a and b:
                first.update({f"{c['id']}|{k}": v for k, v in a["verdicts"].items()})
                second.update({f"{c['id']}|{k}": v for k, v in b["verdicts"].items()})
        return claims.compare(first, second) if first else None


def _named(who, attempts):
    """The evaluator's identity with the models its client reported. Without a report it stays "not reported"."""
    told = {m for a in attempts if a["provider"] == judge.EVALUATOR and a["usage"] for m in a["usage"]["reported_models"]}
    return {**who, "reported_model": ", ".join(sorted(told))} if told else who


# ---------------------------------------------------------------- picking up an earlier run

def resume(c, run_id, work=WORK, **kw):
    """The same run when it never finished, or a linked new one that reuses its finished jobs."""
    old = Ledger(work, run_id)
    plan = old.plan()
    if plan["mode"] != "live":
        raise ConfigError("only a live run can be resumed")
    if plan.get("benchmark", "v1") != c.version:
        raise ConfigError(f"that run belongs to version {plan.get('benchmark', 'v1')} of the benchmark (--benchmark)")
    run = Run(c, plan["config"], plan["ids"], experiment=plan["experiment"], contract_ids=plan["contracts"], work=work, retrieval=plan.get("retrieval"),
              run_id=run_id if plan["state"] == "running" else None, parent=run_id if plan["state"] != "running" else plan["parent"],
              **kw)
    now = run.hashes()
    changed = [k for k in plan["hashes"] if plan["hashes"][k] != now[k]]
    if changed:
        raise ConfigError(f"the run can't be resumed: {', '.join(changed)} changed since it started")
    if run.id != run_id:
        inherit(run, old, lambda name, data: not (data.get("blocked") or data.get("problem")))
    return run


def rejudge(c, cfg, run_id, work=WORK, **kw):
    """Judges the recorded answers of a run again. The app is not called."""
    return _from_records(c, cfg, run_id, "rejudge", ("case_",), work, **kw)


def replay(c, cfg, run_id, work=WORK, **kw):
    """Scores the recorded answers and verdicts of a run again, without any call."""
    return _from_records(c, cfg, run_id, "replay", ("case_", "judge_", "C"), work, **kw)


def _from_records(c, cfg, run_id, mode, kinds, work, **kw):
    old = Ledger(work, run_id)
    plan = old.plan()
    made = plan.get("benchmark", "v1")
    base = JUDGED_ANEW.get(c.version) if mode == "rejudge" else None      # both have the cases of the earlier version unchanged
    if made != c.version and made != base:
        raise ConfigError(f"that run belongs to version {made} of the benchmark (--benchmark)")
    if plan["hashes"]["input"] != input_digest(c if made == c.version else corpus_v23.VERSIONS[made]()):
        raise ConfigError("the people or scripts changed since that run")
    if mode == "replay" and plan["hashes"]["rubric"] != judge.rubric_hash(judge.RUBRICS[c.version]):
        raise ConfigError("the rubric changed since that run; judge it again instead")
    merged = {**plan["config"], "evaluator": cfg["evaluator"], "accounts": cfg["accounts"], "roles": plan["config"]["roles"],
              **({"judge_twice": True} if cfg.get("judge_twice") else {})}
    run = Run(c, merged, plan["ids"], mode, experiment=plan["experiment"], contract_ids=plan["contracts"], parent=run_id, work=work,
              retrieval=plan.get("retrieval"), **kw)
    inherit(run, old, lambda name, data: name.startswith(kinds))
    return run


def inherit(run, old, wanted):
    """Copies finished jobs of an earlier run and remembers that they were reused."""
    run.ledger.create(run.plan())
    names = []
    for file in sorted(os.listdir(os.path.join(old.folder, "jobs"))):
        with open(os.path.join(old.folder, "jobs", file), encoding="utf-8") as f:
            data = json.load(f)
        if file.endswith(".json") and wanted(file, data):
            write_json(os.path.join(run.ledger.folder, "jobs", file), data)
            names.append(file[:-5])
    full = [f"{k}:{i['id']}" for i in run.instances for k in ("case", "judge", "repeat")] + [f"packet:{p['id']}" for p in run.c.packets]
    full += [a for a in run._audit_jobs() if a.startswith("packet:")]
    run.ledger.update(inherited=[n for n in full if os.path.basename(run.ledger._job(n))[:-5] in names])
    run.resumed = True
