"""Controller part: the two AI roles, their settings, and the sub-agent's one-shot jobs.

Settings → AI agents holds one profile per role: a provider with its model, and an effort. Choosing a profile
authorizes nothing: every session still reviews its first send to each role.

- The main agent keeps one conversation per session (`app/remote_chat.py`).
- The sub-agent ("helper") gets a new conversation for every job, with no tools, no web search and only the text
  of that job. Independent jobs run side by side (`app/jobs.py`). End session uses it too
  (`app/session_flow.py`). Before the first job of a session the user reviews the exact input; the permission is
  bound to the destination, the purposes and the names disclosed, and lasts for the session or for one message.
  Declining sends the helper nothing. What each job received is kept in `helper_calls`, in the session's own
  database.
"""
import json
import os
import uuid
from dataclasses import dataclass, field, replace

from app import db, providers, recall, router
from app import sessions_repo as srepo
from app.cancel import Cancelled
from app.jobs import run_all

ROLES = ("main", "sub")
ROLE_NAMES = {"main": "Main agent", "sub": "Sub-agent"}
HELPER_TIMEOUT = 60
MESSAGE_PURPOSES = ("tagging", "selecting", "routing")      # for one message; the others belong to End session
PURPOSES = {"tagging": "find which of your contexts the message is about",
            "selecting": "find which sections the message is about, step by step",
            "routing": "check whether the message asks for a change to a goal or a message for Dot",
            "summary": "write the summary, and note what happened for your goals",
            "observations": "find what to add to the history of your contexts",
            "feelings": "find what you said about how you felt, for Mental State",
            "compare": "compare the new entries with similar earlier ones",
            "overviews": "write short overviews for contexts that changed",
            "organize": "look at how one large context is organized",
            "experiment_summary": "summarize an experiment you finished"}
CHECK_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["ok"],
                "properties": {"ok": {"type": "boolean"}}}


@dataclass(frozen=True)
class Profile:
    provider: str = ""
    effort: str = ""
    confirmed: bool = False       # False: carried over from an earlier version, not chosen by the user yet


@dataclass(frozen=True)
class HelperJob:
    purpose: str
    system: str
    text: str                     # the exact input
    schema: dict
    labels: dict                  # tagging: label -> context ID
    names: dict = field(default_factory=dict)     # ... and context ID -> name
    run: object = None            # selecting: does the job itself, given a function that asks (`app/select_flow.py`)


@dataclass
class PreparedHelper:
    """Helper jobs waiting for the user's permission."""
    session_key: object
    text: str
    jobs: list
    provider_id: str
    destination: dict
    scope: set
    later: list = field(default_factory=list)     # selecting: further names and descriptions a next request may contain


class AgentsMixin:
    # ------------------------------------------------------------------ profiles
    def profile(self, role):
        try:
            data = json.loads(self.pref(f"{role}_agent") or "null")
        except ValueError:
            data = None
        if isinstance(data, dict) and providers.spec(data.get("provider")):
            return Profile(data["provider"], str(data.get("effort") or ""), True)
        old = providers.spec(self.pref("remote_provider")) if role == "main" and data is None else None
        return Profile(old.id, old.default_effort, False) if old else Profile()

    def set_profile(self, role, provider_id, effort=None):
        """Saves the user's choice for a role ("" turns the role off). Refuses a combination the model or the
        installed client doesn't support; nothing is replaced by something similar."""
        if role not in ROLES:
            raise ValueError(role)
        if not provider_id:
            self.set_pref(f"{role}_agent", "{}")
            return
        spec = providers.spec(provider_id)
        if spec is None:
            raise ValueError("unknown provider")
        effort = effort or spec.default_effort
        if effort not in self.efforts_for(provider_id):
            raise ValueError(f"{spec.label} does not support {effort} effort")
        self.set_pref(f"{role}_agent", json.dumps({"provider": provider_id, "effort": effort}))

    def efforts_for(self, provider_id):
        spec = providers.spec(provider_id)
        return providers.supported_efforts(spec, self.provider_status.get(provider_id)) if spec else ()

    def role_block_reason(self, role, provider_id=None, effort=None, persistence=None):
        """Why a role can't be used for this kind of session, or ""."""
        p = self.profile(role)
        provider_id = provider_id or (p.provider if p.confirmed else "")
        spec = providers.spec(provider_id)
        if spec is None:
            if p.provider:
                return f"Confirm {providers.spec(p.provider).label} in Settings → AI agents first."
            return f"Choose a {ROLE_NAMES[role].lower()} in Settings → AI agents first."
        effort = effort or (p.effort if p.provider == provider_id else spec.default_effort)
        av = self.provider_status.get(provider_id)
        if av is not None and not av.ok:
            return f"{spec.label} is unavailable: {av.reason}"
        if effort not in self.efforts_for(provider_id):
            return f"{spec.label} does not support {effort} effort here. Choose another in Settings → AI agents."
        if (persistence or self.current.persistence) == "session_only" and not spec.session_only_ok:
            return spec.session_only_note
        return ""

    def test_agent(self, role):
        """A made-up request that contains nothing of the user's, to see whether the role answers. Emits
        agent_tested with {"role", "ok", "message"}."""
        reason = self.role_block_reason(role, persistence="saved")
        if reason:
            raise ValueError(reason)
        if self.testing is not None:
            raise RuntimeError("a connection test is already running")
        p = self.profile(role)

        def finish(ok, message):
            self.testing = None
            self.listener(self._event("agent_tested", None, {"role": role, "ok": ok, "message": message}))

        self.testing = self.jobs.submit(
            lambda token: self._helper_send(p.provider, p.effort, "This is a connection test.",
                                            'Reply with {"ok": true}.', CHECK_SCHEMA, token),
            lambda data: finish(data.get("ok") is True, "Connected." if data.get("ok") is True
                                else "It answered, but not in the expected format."),
            lambda exc: finish(False, f"The test failed: {exc}"),
            lambda: finish(False, "The test was stopped."))

    # ------------------------------------------------------------------ one helper call
    def _helper_send(self, provider_id, effort, system, text, schema, token, interactive=True, timeout=HELPER_TIMEOUT,
                     started=lambda: None):
        """Runs on the worker. A new conversation every time, no tools, no web search, its own empty folder. `started`
        runs right before the provider may receive something."""
        cwd = os.path.join(self.data_dir, "remote", "helper")
        os.makedirs(cwd, exist_ok=True)
        create_id = str(uuid.uuid4()) if providers.spec(provider_id).client == "claude" else None
        with self.jobs.slots.hold(token, interactive):
            started()
            return self._adapter(provider_id).send(
                conversation_id=create_id, create=True, prompt=text, system=system, schema=schema, cwd=cwd, token=token,
                timeout=timeout, web_search=False, effort=effort).data

    def _log_calls(self, sid, jobs, destination):
        """Records what each job is about to receive. Returns {purpose: call ID}."""
        calls = {job.purpose: db.new_id() for job in jobs}
        self._log_as(sid, jobs, calls, destination)
        return calls

    def _log_as(self, sid, jobs, calls, destination):
        conn = self.conn_for(sid)
        with conn:
            for job in jobs:
                conn.execute("INSERT INTO helper_calls(id, session_id, purpose, provider, model, effort, request_text, "
                             "status, created_utc) VALUES(?,?,?,?,?,?,?,'not_sent',?)",
                             (calls[job.purpose], sid, job.purpose, destination["provider"], destination["model"],
                              destination["effort"], job.text, db.utc_now()))

    def _run_jobs(self, sid, jobs, calls, destination, read, token, interactive=True, timeout=HELPER_TIMEOUT):
        """Runs on the worker: the independent jobs side by side, each result through `read(job, data)`. Returns
        ({purpose: result}, {purpose: error code}). A failed job doesn't affect another one."""
        def mark(cid, status):
            c = self.conn_for(sid)
            with c:
                c.execute("UPDATE helper_calls SET status = ? WHERE id = ?", (status, cid))

        def step_by_step(job):
            """A job of several requests: each is logged like a call of its own, right before it is sent."""
            waiting = [calls[job.purpose]]

            def ask(text, schema, seconds):
                cid = waiting.pop() if waiting else db.new_id()
                if cid != calls[job.purpose]:
                    self.jobs.post(self._log_as, sid, [replace(job, text=text)], {job.purpose: cid}, destination)
                try:
                    data = self._helper_send(destination["provider"], destination["effort"], job.system, text, schema, token, interactive,
                                             max(1, seconds), started=lambda: self.jobs.post(mark, cid, "unknown"))
                except Exception as e:
                    if not isinstance(e, Cancelled):
                        code = getattr(e, "code", "failed")
                        self.jobs.post(mark, cid, "not_sent" if code == "unavailable" else code)
                    raise
                self.jobs.post(mark, cid, "answered")
                return data
            return job.run(ask)

        def one(job):
            if job.run is not None:
                return step_by_step(job)
            result = read(job, self._helper_send(
                destination["provider"], destination["effort"], job.system, job.text, job.schema, token, interactive,
                timeout, started=lambda: self.jobs.post(mark, calls[job.purpose], "unknown")))
            self.jobs.post(mark, calls[job.purpose], "answered")
            return result

        done, failed = {}, {}
        for purpose, (result, exc) in run_all({j.purpose: (lambda j=j: one(j)) for j in jobs}).items():
            if exc is None:
                done[purpose] = result
                continue
            if isinstance(exc, Cancelled) or token.cancelled:
                raise Cancelled()
            failed[purpose] = getattr(exc, "code", "malformed" if isinstance(exc, ValueError) else "failed")
            self.jobs.post(mark, calls[purpose], "not_sent" if failed[purpose] == "unavailable" else failed[purpose])
        return done, failed

    # ------------------------------------------------------------------ permission
    def session_consent(self):
        s = self.session()
        return json.loads(s["consent_json"] or "{}") if s else dict(self.current.consent)

    def _save_consent(self, consent):
        self.current.consent = consent
        if self.current.id:
            srepo.set_consent(self.conn_for(self.current.id), self.current.id, consent)

    def helper_mode(self):
        """How this session finds relevant sections: "directory" (the app finds them in the tree, `app/select_flow.py`), "auto" (the
        sub-agent matches the selected ones), "sections" (every selected one) or "none" (no background). A new session starts
        with "directory" once the tree is set up; one from before keeps what it had."""
        mode = (self.session_consent().get("helper") or {}).get("mode")
        if mode in ("sections", "none"):
            return mode
        if (mode == "directory" or mode is None and self.current.id is None) and self.tree_ready():
            return "directory" if not self.role_block_reason("sub") else "sections"
        return "auto" if not self.role_block_reason("sub") else "sections"

    def set_helper_mode(self, mode):
        """"auto" and "directory" ask for permission again unless it was given before for the same input."""
        if mode not in ("directory", "auto", "sections", "none"):
            raise ValueError(mode)
        if mode == "directory" and not self.tree_ready():
            raise ValueError("Give your contexts a place under Manage contexts first.")
        if mode in ("directory", "auto"):
            reason = self.role_block_reason("sub")
            if reason:
                raise ValueError(reason)
        consent = self.session_consent()
        consent["helper"] = {**(consent.get("helper") or {}), "mode": mode}
        self._save_consent(consent)

    def _helper_jobs(self, text, contexts, goals, catalog):
        """The jobs a message needs and the names they disclose: ([HelperJob], scope)."""
        jobs, scope = [], set()
        if contexts:
            request, labels = recall.tag_request(text, contexts)
            jobs.append(HelperJob("tagging", recall.TAG_SYSTEM, request, recall.tag_schema(labels), labels, {c["id"]: c["name"] for c in contexts}))
            scope |= {f"context:{c['id']}:{c['name']}" for c in contexts}
        names = [g["goal"]["text"] for g in goals]
        explicit = router.rules(text, explicit_only=True)
        if router.gate(text, catalog.names_in(text)) and not explicit.any():
            jobs.append(HelperJob("routing", router.HELPER_ROUTE_SYSTEM, router.helper_request(text, names),
                                  router.ROUTE_SCHEMA, {}))
            scope |= {f"goal:{g['goal']['id']}:{g['goal']['text']}" for g in goals}
        return jobs, scope | {f"purpose:{j.purpose}" for j in jobs}

    def _helper_allowed(self, destination, scope):
        given = self.session_consent().get("helper") or {}
        return given.get("destination") == destination and scope <= set(given.get("scope", []))

    def _helper_destination(self):
        p = self.profile("sub")
        spec = providers.spec(p.provider)
        return {"provider": spec.id, "model": spec.model, "effort": p.effort}

    def prepared_helper(self):
        return self.helper_prepared

    def approve_helper(self, scope="session"):
        """Runs the reviewed jobs. "session" also allows later messages of this session that disclose the same
        names for the same purposes to the same destination; "once" allows only this message."""
        h = self.helper_prepared
        if h is None or h.session_key is not self.current:
            raise ValueError("nothing is waiting for permission")
        if h.destination != self._helper_destination():
            raise ValueError("The sub-agent changed in Settings. Send the message again to review it.")
        self.helper_prepared = None
        if scope == "session":
            consent = self.session_consent()
            old = consent.get("helper") or {}
            known = set(old.get("scope", [])) if old.get("destination") == h.destination else set()
            consent["helper"] = {"mode": self.helper_mode(), "destination": h.destination, "scope": sorted(known | h.scope)}
            self._save_consent(consent)
        self._run_helpers(h)

    def decline_helper(self, use=None):
        """Sends the sub-agent nothing. `use`: continue this session with "sections" (all selected ones) or "none"
        (no background); None cancels the message, which stays in the composer."""
        h, self.helper_prepared = self.helper_prepared, None
        if use is None or h is None:
            return
        self.set_helper_mode(use)
        self.prepare_remote(h.text)

    # ------------------------------------------------------------------ running the jobs
    def _run_helpers(self, h):
        """The jobs of one message, then the main request is built. A failed job never widens what is used: no tags
        means no background."""
        cur = self.current
        sid = self._ensure_row()               # what the helper receives is logged with the session from here on
        conn = self.conn_for(sid)
        if not srepo.get_session(conn, sid)["draft_text"].strip():
            srepo.set_draft(conn, sid, h.text)
        calls = self._log_calls(sid, h.jobs, h.destination)

        def read(job, data):
            return recall.parse_tags(data, job.labels, job.names) if job.purpose == "tagging" else router.from_helper(data, h.text)

        def work(token):
            return self._run_jobs(sid, h.jobs, calls, h.destination, read, token)[0]     # a failed one is left out

        def done(out):
            self.preparing = None
            if self.current is cur:
                self._continue_remote(h.text, "pc", out, {j.purpose for j in h.jobs})

        def failed(exc):
            self.preparing = None
            self.listener(self._event("remote_failed", sid, {"message": "The message could not be prepared.",
                                                             "origin": "pc"}))

        def cancelled():
            self.preparing = None
            self.listener(self._event("remote_failed", sid, {
                "message": "Stopped. The main agent received nothing.", "origin": "pc"}))

        self.preparing = self.jobs.submit(work, done, failed, cancelled)

    def helper_log(self, session_id=None):
        """What the sub-agent received in this session, oldest first."""
        sid = session_id or self.current.id
        return [dict(r) for r in self.conn_for(sid).execute(
            "SELECT * FROM helper_calls WHERE session_id = ? ORDER BY created_utc, rowid", (sid,))] if sid else []
