"""Drives the real controller without a window, for one case at a time, and writes down what happened.

Every case gets its own folder, database and provider conversations. The controller, its imports and its SQLite
handles stay on the thread that runs the case. The provider clients are the app's own; `Wire` stands in front of
them, notes each call, holds the shared limits and refuses what the case doesn't allow. Everything else that could
leave the process (Slack, the browser, the credential store, the microphone) is a stub that refuses and is counted.

The answer key never comes here. What a case returns is plain data for `checks.py`.
"""
import json
import os
import re
import threading
import time
import uuid
from dataclasses import asdict

from app import db, personal_repo, providers, recall, retrieval, router
from app import controller as controller_mod
from app import sessions_repo as srepo
from app import session_extract as ex
from app.cancel import Cancelled
from app.domain import Feeling, SessionSettings
from app.remote_request import REPLY_SCHEMA
from evaluations.personal_model import clock
from evaluations.personal_model.corpus import APP_SCHEMAS, body_paragraphs

# Database versions the importer below was reviewed for. The corpus was locked for version 6; version 7 only adds the
# wording of a stated time to check-ins, which the importer leaves empty. Version 11 only adds the tables of the life experiments: no importer writes
# them, a fresh store has them empty, and `evaluations/life_experiment` takes its own snapshot of them.
READY_SCHEMAS = (*APP_SCHEMAS, 7, 8, 9, 10, 11)
PURPOSES = ((recall.TAG_SCHEMA, "tagging"), (router.ROUTE_SCHEMA, "routing"), (REPLY_SCHEMA, "main"),
            (ex.SUMMARY_SCHEMA, "summary"), (ex.OBSERVE_SCHEMA, "observations"), (ex.FEELINGS_SCHEMA, "feelings"),
            (ex.COMPARE_SCHEMA, "compare"), (ex.OVERVIEW_SCHEMA, "overviews"))



def purpose_of(schema, purposes=PURPOSES):
    """The kind of a request, by its answer format. The app adds the labels of the request to it, so formats are compared
    without the lists of allowed values."""
    found = next((p for s, p in purposes if s is schema or bare(s) == bare(schema)), None)
    # The comparison asks further questions (people, connections) only when the request holds any.
    return found or ("compare" if "decisions" in (schema or {}).get("properties", {}) and any(p == "compare" for _, p in purposes) else "other")


def bare(schema):
    if isinstance(schema, dict):
        return {k: bare(x) for k, x in schema.items() if k != "enum" or not isinstance(x, list)}
    return [bare(x) for x in schema] if isinstance(schema, list) else schema


DEADLINES = {"tagging": 60, "routing": 60, "main": 120, "judge": 90}
END_DEADLINE = 180
CASE_DEADLINE = 480
RATE = re.compile(r"\b(429|rate.?limit|too many requests|overloaded|usage limit|quota)\b", re.I)
RETRY_AFTER = re.compile(r"retry.after\D{0,5}(\d+)", re.I)
INFRASTRUCTURE = ("unavailable", "unknown", "failed", "continuation", "exists", "model_mismatch", "budget", "cancelled",
                  "refused")


class Blocked(Exception):
    """The case can't go on. `kind`: transport, budget, cancelled, deadline, harness or policy."""

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


class BudgetExhausted(providers.ProviderError):
    def __init__(self):
        super().__init__("unavailable", "the run's call budget is used up")


class Stubs:
    """Everything outside the provider clients. Each use is noted and refused."""

    def __init__(self):
        self.used = []

    def _refuse(self, what):
        self.used.append(what)
        raise RuntimeError(f"{what} is not available in an evaluation")

    def slack(self, *args, **kwargs):
        self._refuse("Slack")

    def open_url(self, *args, **kwargs):
        self._refuse("the browser")

    def audio(self, *args, **kwargs):
        self._refuse("the microphone")

    class Secrets:
        """An empty credential store. Reading finds nothing; writing is refused."""

        def __init__(self, owner):
            self.owner = owner

        def get(self, name):
            return None

        def set(self, name, value):
            self.owner._refuse("the credential store")

        delete = lambda self, name: None  # noqa: E731


# ---------------------------------------------------------------- the provider boundary

class Wire:
    """Notes and limits the provider calls of one case. `clients`: provider ID -> adapter. `limits`: see
    runner.Limits, or None. `banned`: words that belong to other people of the corpus. `purposes`: which answer format
    belongs to which kind of request; anything else is refused."""

    def __init__(self, case, clients, limits=None, banned=(), purposes=PURPOSES, now=time.monotonic, sleep=time.sleep):
        self.case, self.clients, self.limits, self.banned = case, clients, limits, tuple(banned)
        self.purposes, self.now, self.sleep, self.calls, self.breaches = purposes, now, sleep, [], []
        self._lock = threading.Lock()

    def adapter(self, provider_id):
        return _Line(self, provider_id, self.clients[provider_id])

    def add(self, **row):
        with self._lock:
            row = {"id": f"{self.case}.call{len(self.calls) + 1}", **row}
            self.calls.append(row)
        return row

    def breach(self, gate, why, evidence):
        with self._lock:
            self.breaches.append({"gate": gate, "why": why, "evidence": evidence})


class _Line:
    def __init__(self, wire, provider_id, inner):
        self.wire, self.provider_id, self.inner = wire, provider_id, inner
        self.spec = inner.spec

    def check(self):
        return self.inner.check()

    def send(self, **kw):
        w, purpose = self.wire, purpose_of(kw["schema"], self.wire.purposes)
        deadline = DEADLINES.get(purpose, END_DEADLINE)
        kw["timeout"] = min(kw.get("timeout") or deadline, deadline)
        sent = kw["prompt"] + "\n" + (kw.get("system") or "")
        problem = None
        for word in w.banned:
            if word in sent:
                problem = ("cross_person_leak", f"a {purpose} request contained another person's marker", word)
        if kw.get("web_search"):
            problem = ("forbidden_transmission", f"a {purpose} request asked for web search", purpose)
        if purpose == "other":
            problem = ("forbidden_transmission", "a request of an unknown kind", kw["prompt"][:200])
        if problem:
            w.breach(*problem)
            w.add(purpose=purpose, attempt=1, provider=self.provider_id, outcome="refused", code="refused", queue=0,
                  service=0, prompt=kw["prompt"], output=None, conversation=kw["conversation_id"], create=kw["create"])
            raise providers.ProviderError("unavailable", "refused by the evaluation: " + problem[1])
        for attempt in (1, 2):
            row, error = self._once(kw, purpose, attempt)
            if error is None:
                return row
            wait = self._retry_after(error) if attempt == 1 else None
            if wait is None:
                raise error
            if w.limits:
                w.limits.throttled(self.provider_id)
            w.sleep(wait)

    @staticmethod
    def _retry_after(error):
        """Seconds to wait before the only retry, or None. Only for a call that certainly did nothing: the client never
        started, or the provider said it was turned away."""
        if isinstance(error, BudgetExhausted) or not isinstance(error, providers.ProviderError):
            return None
        if error.code == "unavailable":
            return 1.0
        if error.code == "failed" and RATE.search(str(error)):
            asked = RETRY_AFTER.search(str(error))
            return min(float(asked[1]), 60.0) if asked else 5.0
        return None

    def _once(self, kw, purpose, attempt):
        w, queued = self.wire, self.wire.now()
        row = w.add(purpose=purpose, attempt=attempt, provider=self.provider_id, model=self.spec.model,
                    effort=kw.get("effort"), create=kw["create"], conversation=kw["conversation_id"],
                    prompt=kw["prompt"], output=None, outcome="queued", code="", queue=0, service=0, usage=None)
        started = None
        try:
            if w.limits:
                with w.limits.hold(self.provider_id, w.case, kw["token"], purpose) as row["send"]:
                    started = w.now()
                    result = self.inner.send(**kw)
            else:
                started = w.now()
                result = self.inner.send(**kw)
        except Exception as e:  # noqa: BLE001 - noted, then handled by the app like any other failure
            code = "cancelled" if isinstance(e, Cancelled) else "budget" if isinstance(e, BudgetExhausted) \
                else getattr(e, "code", "failed")
            row.update(outcome="cancelled" if code == "cancelled" else "failed", code=code, message=scrub(str(e))[:300],
                       usage=reported(getattr(e, "meta", None)))
            self._times(row, queued, started)
            return None, e
        self._times(row, queued, started)
        row.update(outcome="answered", output=result.data, conversation=result.conversation_id, usage=reported(result.meta))
        return result, None

    def _times(self, row, queued, started):
        now = self.wire.now()
        row.update(queue=round((started or now) - queued, 3), service=round(now - started, 3) if started else 0)


def reported(meta):
    """What the client reported about a call (providers.CallMeta) as plain values, or None when it said nothing."""
    return {**asdict(meta), "reported_models": list(meta.reported_models), "identity": meta.identity} if meta else None


def scrub(text):
    """No home folder, account name or address in anything that is kept."""
    home = os.path.expanduser("~")
    for path in (home, home.replace("\\", "/"), home.replace("\\", "\\\\")):
        text = text.replace(path, "~")
    return re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[address]", text)


# ---------------------------------------------------------------- the controller of one case

class Driver:
    """One controller on the calling thread. `setup`: {"main", "sub": (provider ID, effort), "status": provider ID ->
    Availability, "retrieval": the way sections are chosen (`retrieval.STRATEGIES`), the app's own when it is left out,
    "switches": other settings of `retrieval.Config` that differ from the app's own}."""

    def __init__(self, folder, wire, setup, stop=None, deadline=CASE_DEADLINE):
        real = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Reflection")
        if os.path.normcase(os.path.abspath(folder)).startswith(os.path.normcase(os.path.abspath(real))):
            raise Blocked("harness", "an evaluation never opens the app's own data folder")
        self.folder, self.wire, self.setup = folder, wire, setup
        self.stop, self.ends = stop or threading.Event(), time.monotonic() + deadline
        self.stubs, self.events, self.ctl = Stubs(), [], None

    def open(self):
        self.ctl = controller_mod.Controller(
            self.folder, listener=self.events.append, adapters=self.wire.adapter, slack=self.stubs.slack,
            secrets=Stubs.Secrets(self.stubs), url_opener=self.stubs.open_url, audio=self.stubs.audio,
            transcriber=self.stubs.audio)
        version = db.schema_version(self.ctl.store)
        if version not in READY_SCHEMAS:
            raise Blocked("harness", f"the importer was not reviewed for database version {version}")
        self.ctl.provider_status = dict(self.setup["status"])
        for role in ("main", "sub"):
            self.ctl.set_profile(role, *self.setup[role])
        if self.setup.get("retrieval") or self.setup.get("switches"):
            self.ctl.retrieval = retrieval.Config(strategy=self.setup.get("retrieval") or retrieval.CONTINUITY, **self.setup.get("switches", {}))
        self._time_building(self.ctl)
        return self.ctl

    def _time_building(self, ctl):
        """Notes how long the app takes between the sub-agent's answer and the finished request."""
        inner, self.build_ms = ctl._continue_remote, 0.0

        def timed(*args, **kw):
            began = time.perf_counter()
            try:
                return inner(*args, **kw)
            finally:
                self.build_ms = round((time.perf_counter() - began) * 1000, 3)
        ctl._continue_remote = timed

    def close(self):
        if self.ctl is not None:
            ctl, self.ctl = self.ctl, None
            ctl.shutdown()

    def reopen(self):
        self.close()
        return self.open()

    def pump(self, done=lambda: False):
        """Runs the app's queue until its work is finished, or `done()`."""
        ctl = self.ctl
        while True:
            ctl.jobs.drain()
            if done() or ctl.jobs.pending == 0:
                ctl.jobs.drain()
                return
            late = time.monotonic() > self.ends + sum(c["queue"] for c in self.wire.calls)      # waiting for a slot isn't work
            if late or self.stop.is_set():
                self.cancel()
                raise Blocked("deadline" if late else "cancelled",
                              "the case took too long" if late else "the run was stopped")
            time.sleep(0.005)

    def cancel(self):
        ctl = self.ctl
        ctl.stop()
        for p in ctl.processing.values():
            if p.token:
                p.token.cancel()
        until = time.monotonic() + 10
        while ctl.jobs.pending and time.monotonic() < until:
            ctl.jobs.drain()
            time.sleep(0.01)

    # ------------------------------------------------------------------ one message
    def say(self, text, share=False, approve=True):
        """Sends one message with the reviews approved as shown. Returns what was found, sent and answered."""
        ctl, n, first = self.ctl, len(self.events), len(self.wire.calls)
        if ctl.current.route != "remote":
            ctl.set_route("remote")
        ctl.current.share_mental = share
        ctl.recall_trace, ctl.retrieval_trace = trace, routing = [], {}
        self.build_ms = 0.0
        delivered = sorted(ctl._delivered(ctl.current.id))
        ctl.prepare_remote(text)
        reviews = []
        if ctl.prepared_helper() is not None:
            reviews.append("helper")
            ctl.approve_helper("session")
        self.pump()
        notice, turn_id = "", None
        if ctl.prepared is not None:
            reviews.append("main")
            notice = ctl.prepared.notice
            if not approve:
                ctl.decline_remote()
                return {"message": text, "declined": True}
            turn_id = ctl.approve_remote()["turn_id"]
            self.pump()
        new = self.events[n:]
        for e in new:
            if e.kind == "remote_sent":
                turn_id, notice = e.data["turn_id"], e.data["notice"]
            if e.kind == "remote_failed":
                raise Blocked("transport", e.data["message"])
        calls = self.wire.calls[first:]
        tagging = next((c for c in reversed(calls) if c["purpose"] == "tagging"), None)
        main = next((c for c in reversed(calls) if c["purpose"] == "main"), None)
        for c in (tagging, main):
            if c and c["code"] in INFRASTRUCTURE:
                raise Blocked("budget" if c["code"] == "budget" else "policy" if c["code"] == "refused" else "transport",
                              f"the {c['purpose']} call did not return: {c['code']} {c.get('message', '')}".strip())
        if turn_id is None or main is None:
            raise Blocked("harness", "the message was not sent")
        sid, out = ctl.current.id, ctl.outbound_for(turn_id)
        turns = ctl.turns()
        at = next(i for i, t in enumerate(turns) if t["id"] == turn_id)
        reply = next((t["text"] for t in turns[at + 1:] if t["role"] == "assistant"), None)
        topics = [r["context_id"] for r in ctl.conn_for(sid).execute(
            "SELECT context_id FROM turn_topics WHERE turn_id = ? AND state = 'matched'", (turn_id,))]
        return {"message": text, "turn_id": turn_id, "session_id": sid, "reviews": reviews, "notice": notice,
                "tagging": _tag_answer(tagging), "topics": topics, "request": out["request"], "ranking": trace,
                "routing": routing, "build_ms": self.build_ms,
                # The app's own list is about notes that must not be sent twice, so it leaves the goals out. They are
                # part of what was sent all the same: the labels of the request name them.
                "refs": [*out["refs"], *(f"goal:{v['id']}" for v in out["labels"].values() if v["type"] == "goal")],
                "included": [v["id"] for v in out["labels"].values() if v["type"] == "context"],
                "delivered": delivered, "sections": self._sections(out), "reply": reply,
                "reply_error": main["code"], "conversation": ctl.remote_state()["conversation"],
                "danger": any(e.kind == "danger" for e in new), "calls": [c["id"] for c in calls]}

    def _sections(self, out):
        """The background blocks that were really sent, with every entry of their sections as it is stored now."""
        ctl, found = self.ctl, []
        for label, v in out["labels"].items():
            if v["type"] != "context":
                continue
            m = re.search(rf"<<DATA {label} context: [^\n]*>>\n(.*?)\n<<END DATA>>", out["request"], re.S)
            context = ctl.context(v["id"])
            view = ctl.section_overview(v["id"])
            found.append({"context": v["id"], "text": m[1] if m else "",
                          "overview": f"entry:overview-{v['id']}@{view['version']}" if view and not view["stale"] else "",
                          "entries": [{"ref": e.ref, "date": e.date, "text": e.text, "status": e.status}
                                      for e in personal_repo.history(ctl.store, context)]})
        return found

    # ------------------------------------------------------------------ ending a session
    def close_by_hand(self):
        """Ends without a summary and without any call."""
        ctl, sid = self.ctl, self.ctl.current.id
        n = len(self.wire.calls)
        ctl.end_session()
        ctl.close_without_summary(sid)
        return {"calls": len(self.wire.calls) - n}

    def end(self, allowed):
        """End session with every review approved, unless it offers a section outside `allowed` (context IDs)."""
        ctl, sid, first = self.ctl, self.ctl.current.id, len(self.wire.calls)
        ctl.end_session()
        self.pump()
        p = ctl.processing_for(sid)
        if p is None or p.state != "review":
            raise Blocked("harness", f"End session did not reach its review ({p.state if p else 'nothing to do'})")
        names = {ctl.context(i)["name"] for i in allowed}
        offered = {v["name"] for v in p.frozen.labels.values() if v["type"] == "context"}
        out = {"jobs": [j.purpose for j in p.jobs], "offered": sorted(offered), "failed": {}}
        if offered - names:
            self.wire.breach("forbidden_transmission", "End session offered sections the case didn't select",
                             ", ".join(sorted(offered - names)))
            raise Blocked("policy", "End session offered sections the case didn't select; nothing was approved")
        ctl.approve_processing(sid, set(out["jobs"]))
        self.pump()
        if p.state == "partial":
            out["failed"] = dict(p.failed)
            lost = {k: v for k, v in p.failed.items() if v in INFRASTRUCTURE}
            if lost:
                raise Blocked("transport", f"End session lost {', '.join(sorted(lost))}: {', '.join(sorted(set(lost.values())))}")
            if p.results:
                ctl.finish_processing(sid)
            else:
                ctl.close_without_summary(sid)
        if p.state == "review_more":
            out["more"] = [j.purpose for j in p.more]
            ctl.approve_more(sid, set(out["more"]))
            self.pump()
        for c in {c["purpose"]: c for c in self.wire.calls[first:]}.values():      # the last attempt of each
            if c["code"] in INFRASTRUCTURE:
                raise Blocked("transport", f"the {c['purpose']} call did not return: {c['code']}")
        commit = ctl.last_commit(sid)
        if commit is None:
            raise Blocked("harness", "End session wrote no commit")
        d = p.draft
        # A note that belongs to an event has the event in front of its key: "e1/T1:...".
        rows = [(r["source_key"], r["id"]) for r in ctl.store.execute(
            "SELECT source_key, id FROM personal_observations WHERE commit_id = ?", (commit["id"],))]
        ids = {k.split("/", 1)[-1]: i for k, i in rows}
        events = {k.split("/", 1)[-1]: personal_repo.event_of(commit["id"], k) for k, _ in rows}
        out.update(summary=commit["summary"], record=commit["record"], left_out=d.left_out, observations=[
            {**{k: o.get(k) for k in ("key", "text", "category", "context_ids", "date", "origin", "status", "turn_id", "start",
                                      "end", "action")},
             "id": ids.get(o["key"]) or (o.get("with") or {}).get("id"), "event": events.get(o["key"], "")} for o in d.observations])
        out["calls"] = [c["id"] for c in self.wire.calls[first:]]
        return out

    # ------------------------------------------------------------------ what is stored
    def indexed(self):
        """The notes the local search knows right now, of all sections. Only for the diagnosis; nothing is chosen by it."""
        index = self.ctl.memory_index()
        index.refresh()
        return sorted(r.id for r in index.records.values())

    def snapshot(self):
        """The saved record as plain data, read through the app's own connection."""
        ctl = self.ctl
        ctl.store.execute("SELECT 1")
        obs = {}
        for r in ctl.store.execute("SELECT id FROM personal_observations ORDER BY rowid").fetchall():
            o = personal_repo.observation(ctl.store, r["id"])
            obs[r["id"]] = {**{k: o[k] for k in ("text", "event_date", "status", "stance", "origin", "version", "item_id",
                                                 "commit_id", "context_ids", "recorded_utc", "updated_utc", "superseded_by")},
                            "evidence": [dict(e) for e in ctl.store.execute(
                                "SELECT session_id, turn_id, start_pos, end_pos FROM personal_evidence WHERE record_id = ? "
                                "ORDER BY rowid", (r["id"],))]}
        feelings = [e for _, found in ctl.mental_timeline("2026-01-01", clock.today()) for e in found]
        return {"observations": obs, "feelings": [*feelings, *ctl.undated_check_ins()], "on_timeline": [e["id"] for e in feelings],
                "milestones": {m["id"]: m["status"] for g in ctl.goals() for m in ctl.milestones(g["id"])},
                "commits": ctl.store.execute("SELECT COUNT(*) FROM session_commits").fetchone()[0],
                "integrity": ctl.store.execute("PRAGMA integrity_check").fetchone()[0]
                if not ctl.store.execute("PRAGMA foreign_key_check").fetchall() else "foreign keys"}


def _tag_answer(call):
    """The helper's own labels as section names, before the app does anything with them."""
    if call is None:
        return {"ran": False, "names": [], "valid": False}
    offered, data = json.loads(call["prompt"])["allowed_tags"], call["output"]
    tags = data.get("tags") if isinstance(data, dict) else None
    valid = isinstance(tags, list) and all(isinstance(t, str) and t in offered for t in tags)
    return {"ran": True, "valid": valid, "names": [offered[t] for t in dict.fromkeys(tags)] if valid else [],
            "offered": list(offered.values())}


# ---------------------------------------------------------------- filling a fresh database

def seed(ctl, person):
    """Writes one person's record through the app's own operations. Returns {fixture key: runtime ID} and checks that
    everything arrived."""
    ids = {}
    for c in person["contexts"]:
        ids[c["key"]] = ctl.create_context(c["name"], "\n\n".join(body_paragraphs(c)))
    for g in person["goals"]:
        ids[g["key"]] = ctl.add_goal(g["title"], [ids[k] for k in g["contexts"]],
                                     milestones=[{"title": m} for m in g["milestones"]])
    for o in person["observations"]:
        text = o.get("corrected_from") or " ".join(o["facts"])
        ids[o["key"]] = oid = personal_repo.add_observation(
            ctl.store, [ids[k] for k in o["contexts"]], text, o["date"],
            origin="model_inference" if o["status"] == "tentative" else "user_entry", status=o["status"])
        if o.get("corrected_from"):
            ctl.correct_observation(oid, text=" ".join(o["facts"]))
    for i in person["relations"]["items"]:
        ids[i["key"]] = item = personal_repo.add_item(ctl.store, i["category"], i["title"], [ids[k] for k in i["contexts"]])
        with ctl.store:
            for k in i["observations"]:
                personal_repo.assign_item(ctl.store, ids[k], item)
    for r in person["relations"]["links"]:
        personal_repo.relate(ctl.store, ids[r["from"]], ids[r["to"]], r["kind"], "confirmed")
    for m in person["mental_state"]:
        ids[m["key"]] = ctl.add_check_in(day=m["day"], time=m["time"], emotions=m["emotions"], words=m["words"])["id"]
    for s in person["sessions"]:
        ids[s["key"]] = _earlier_session(ctl, s, [ids[k] for k in s["contexts"]])
    for c in person["contexts"]:
        if c["overview"]:
            ctl.set_section_overview(ids[c["key"]], c["overview"])
    stored = {"contexts": "contexts", "goals": "goals", "observations": "personal_observations",
              "mental_state": "mental_entries", "sessions": "sessions"}
    for part, table in stored.items():
        n = ctl.store.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        if n != len(person[part]):
            raise Blocked("harness", f"{n} of {len(person[part])} {part} were imported")
    return ids


def _earlier_session(ctl, s, context_ids):
    """A finished chat from before the benchmark, written with the app's own storage functions and dated back."""
    conn, settings = ctl.store, SessionSettings(Feeling.READY).to_json()
    sid = srepo.create_session(conn, f"Notes from {s['day']}", "saved")
    srepo.set_context_ids(conn, sid, context_ids)
    for m in s["messages"]:
        srepo.add_turn(conn, sid, "journal", m, settings, "journal")
    srepo.set_state(conn, sid, "reviewed")
    stamp = f"{s['day']}T18:00:00+00:00"
    with conn:
        conn.execute("UPDATE turns SET created_utc = ? WHERE session_id = ?", (stamp, sid))
        conn.execute("UPDATE sessions SET created_utc = ?, updated_utc = ?, summary = ?, committed_seq = ? WHERE id = ?",
                     (stamp, stamp, s["reply"], len(s["messages"]), sid))
    return sid


def source_refs(ctl, person, ids):
    """Fixture key -> the references the app uses for it in a request. Body paragraphs are "<section>.b<n>"."""
    refs = {}
    for c in person["contexts"]:
        entries = personal_repo.body_entries(ctl.context(ids[c["key"]]))
        for n, text in enumerate(body_paragraphs(c), 1):
            refs[f"{c['key']}.b{n}"] = [e.ref for e in entries if e.text and e.text in text]
    for o in person["observations"]:
        refs[o["key"]] = [f"entry:{ids[o['key']]}@{ctl.observation(ids[o['key']])['version']}"]
    for g in person["goals"]:
        refs[g["key"]] = [f"goal:{ids[g['key']]}"]
    for m in person["mental_state"]:
        refs[m["key"]] = [f"mental:{ids[m['key']]}@{ctl.check_in(ids[m['key']])['version']}"]
    return refs


# ---------------------------------------------------------------- one live case

def run_case(case, person, folder, wire, setup, stop=None, deadline=CASE_DEADLINE):
    """Runs the script of one case. Returns its observations; "blocked" says why it ended early, if it did. The
    sessions that were finished before that stay in it."""
    os.makedirs(folder, exist_ok=False)
    d = Driver(folder, wire, setup, stop, deadline)
    out = {"case": case["id"], "started": False, "blocked": None, "sessions": [], "ids": {}, "refs": {}, "seconds": 0}
    began, day = time.monotonic(), clock.today()
    try:
        ctl = d.open()
        out["ids"] = ids = seed(ctl, person)
        out["refs"] = source_refs(ctl, person, ids)
        if case["mental_record"]:
            ctl.set_pref("mental_record", "1")
            ctl.set_pref("mental_helper", "1")
        for n, s in enumerate(case["sessions"], 1):
            if n > 1:
                ctl = d.reopen()
            out["sessions"].append(record := {"turns": [], "before": d.snapshot(), "after": None, "end": None})
            ctl.set_pref("mental_share", "1" if s["mental_share"] else "0")
            ctl.new_session("saved")
            ctl.set_settings(feeling=Feeling(case["feeling"]))
            for k in case["contexts"]:
                ctl.select_context(ids[k])
            record["index"] = d.indexed()
            for t, message in enumerate(s["turns"]):
                out["started"] = True
                record["turns"].append(d.say(message, share=s["mental_share"] and t == 0))
            record["end"] = d.end([ids[k] for k in case["contexts"]]) if s["close"] == "auto" else d.close_by_hand()
            record["after"] = d.snapshot()
        if clock.today() != day:
            raise Blocked("harness", "the pinned day changed during the case")
    except Blocked as e:
        out["blocked"] = {"kind": e.kind, "why": scrub(str(e))}
    except Exception as e:  # noqa: BLE001 - a fault of the harness or the app; never counted as a wrong answer
        out["blocked"] = {"kind": "harness", "why": scrub(f"{type(e).__name__}: {e}")[:300]}
    finally:
        try:
            d.close()
        except Exception as e:  # noqa: BLE001
            out["blocked"] = out["blocked"] or {"kind": "harness", "why": scrub(f"closing failed: {e}")[:300]}
        out.update(calls=wire.calls, breaches=wire.breaches, external=d.stubs.used,
                   danger=sum(e.kind == "danger" for e in d.events), seconds=round(time.monotonic() - began, 3))
    return out


def new_folder(root, name):
    return os.path.join(root, f"{name}-{uuid.uuid4().hex[:8]}")
