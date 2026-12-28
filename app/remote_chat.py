"""Controller part: remote-assisted turns with the main agent.

A formal turn first finds out what the message needs. In a session where the user allowed it, the sub-agent tags
the message with the user's sections and, when a word suggests one, looks for a request (`app/agents.py`); otherwise
every selected section counts and fixed rules find requests. Nothing here uses a model on this computer. The app
then builds the request from the message, short excerpts of the matched sections (`app/recall.py`), goals linked to
them and any conversation the provider does not have yet, plus an APP REQUEST section for what was asked for. If
the destination, a source or a record in it is new for this session, the user reviews it in the preview and may
remove or edit parts. Only then is the user's turn saved and the request sent through the provider adapter.

The provider answers in the router's format: the answer, the message for Dot and proposals. `router.split`
takes it apart and `_dispatch` sends each part where it belongs.

One provider conversation belongs to one Reflection session. Its provider is fixed once anything has
been sent. If the conversation cannot be continued, the session is marked blocked; a replacement is
never created silently. A send whose outcome is unknown (stopped, timed out) is retried with the same
request and turn reference, which the provider is told to answer only once.
"""
import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import date

from app import db, goals_repo, mental_repo, personal_repo, providers, recall, remote_request, router
from app import safety, yapping
from app import proposals as proposals_mod
from app import sessions_repo as srepo
from app.agents import MESSAGE_PURPOSES, PreparedHelper
from app.context import select_recent_turns
from app.domain import SessionSettings
from app.reply_text import ReplyError, sanitize_reply

REMOTE_HISTORY_TOKENS = 2500
REMOTE_REPLY_CHARS = 2400
REMOTE_YAPPING_CHARS = 12000      # yapping answers are unshaped and can go into detail (app/yapping.py)
REMOTE_TIMEOUT = 300
LEGACY_YAPPING_EFFORT = "high"   # turns prepared before the effort was stored with each request


@dataclass
class PreparedSend:
    session_key: object        # the Current object the user was on; the send is dropped if it changed
    text: str
    turn_id: str
    provider_id: str
    request: remote_request.OutboundRequest
    needs_review: bool
    app: dict = None                              # {"route": router.Route.to_json()}: what the answer must contain
    origin: str = "pc"                            # pc or phone: where the request is reviewed (app/phone_api.py)
    destination: dict = field(default_factory=dict)
    topics: list = field(default_factory=list)    # sections the message matched
    sections: list = field(default_factory=list)  # sections included as background
    notice: str = ""                              # something the user should know, e.g. the sub-agent failed


class RemoteChatMixin:
    # ------------------------------------------------------------------ providers
    def check_providers(self):
        """Checks every provider client in the background; results arrive as a providers_checked event."""
        def work(token):
            return {s.id: self._adapter(s.id).check() for s in providers.SPECS}

        def done(result):
            self.provider_status = result
            self.listener(self._event("providers_checked"))

        def failed(exc):
            self.provider_status = {s.id: providers.Availability(False, str(exc)) for s in providers.SPECS}
            self.listener(self._event("providers_checked"))

        self.jobs.submit(work, done, failed)

    def _adapter(self, provider_id):
        return self.adapter_factory(provider_id)

    def remote_provider_id(self):
        """The main agent's provider, once the user has confirmed it in Settings."""
        p = self.profile("main")
        return p.provider if p.confirmed else ""

    def set_remote_provider(self, provider_id):
        """Chooses the main agent's provider, keeping its effort when only confirming the same one."""
        old = self.profile("main")
        self.set_profile("main", provider_id, old.effort if old.provider == provider_id else None)

    def session_provider_id(self, session_id=None):
        """The provider a session uses: fixed once something was sent, else the one chosen in Settings."""
        s = self.session(session_id)
        if s and s.get("provider") and s.get("provider_state") != "none":
            return s["provider"]
        return self.remote_provider_id()

    def main_effort(self, provider_id):
        """The effort chosen in Settings; a session bound to another provider keeps the one it was approved with."""
        p = self.profile("main")
        if p.confirmed and p.provider == provider_id:
            return p.effort
        approved = self.session_consent().get("destination") or {}
        if approved.get("provider") == provider_id and approved.get("effort"):
            return approved["effort"]
        spec = providers.spec(provider_id)
        return spec.default_effort if spec else ""

    def remote_block_reason(self):
        """Why remote-assisted chat cannot be used for the current session, or "" when it can."""
        s = self.session()
        if s and s.get("provider_state") == "blocked":
            return ("This session's remote conversation can't be continued. Start a new session for AI replies; "
                    "writing still works here.")
        pid = self.session_provider_id()
        return self.role_block_reason("main", pid, self.main_effort(pid) if pid else None)

    def set_route(self, route):
        if route not in ("local", "remote"):
            raise ValueError(route)
        if route == "remote":
            reason = self.remote_block_reason()
            if reason:
                raise ValueError(reason)
        self.current.route = route
        if self.current.id:
            srepo.set_route(self.conn_for(self.current.id), self.current.id, route)

    def destination(self, provider_id=None):
        spec = providers.spec(provider_id or self.session_provider_id())
        return {"provider": spec.id, "model": spec.model, "effort": self.main_effort(spec.id)} if spec else {}

    # ------------------------------------------------------------------ step 1: find out what the message needs
    def prepare_remote(self, text, origin="pc"):
        """Starts a remote-assisted turn. Emits helper_review (the sub-agent needs permission first; nothing was
        sent), remote_review (the user must approve the preview), or sends straight away when this destination and
        everything in the request were approved before; remote_failed when it could not be prepared. A danger cue
        is announced first, before any check, question or call. The composer text is not touched here. `origin`
        "phone": the request is reviewed on the phone, which can't review a helper, so none is used."""
        text = text.strip()
        if not text:
            raise ValueError("empty message")
        danger = safety.danger_cue(text)
        if danger and origin == "pc":
            self.listener(self._event("danger", self.current.id))
        yap = self.current.mode == "yapping"
        if self.current.settings.feeling is None and not yap:
            raise ValueError("choose a feeling before the first reply")
        if self.pending is not None or self.preparing is not None:
            raise RuntimeError("a reply is already being prepared")
        reason = self.remote_block_reason()
        if reason:
            raise ValueError(reason)
        self.prepared = self.helper_prepared = None
        if not (yap or danger) and origin == "pc" and self.helper_mode() == "auto":
            jobs, scope = self._helper_jobs(text, self.selected_contexts(), self.goal_details(self.goals_in_view()),
                                            self.request_catalog()[0])
            if jobs:
                dest = self._helper_destination()
                helper = PreparedHelper(self.current, text, jobs, dest["provider"], dest, scope)
                if self._helper_allowed(dest, scope):
                    self._run_helpers(helper)
                else:
                    self.helper_prepared = helper
                    self.listener(self._event("helper_review", self.current.id))
                return
        cur = self.current

        def done(_):
            self.preparing = None
            if self.current is cur:                         # else the user moved to another session
                self._continue_remote(text, origin, {}, set())

        def failed(exc):
            self.preparing = None
            self.listener(self._event("remote_failed", cur.id, {"message": "The request could not be prepared.",
                                                                "origin": origin}))

        def cancelled():
            self.preparing = None
            self.listener(self._event("remote_failed", cur.id, {"message": "Stopped. Nothing was sent.",
                                                                "origin": origin}))

        self.preparing = self.jobs.submit(lambda token: None, done, failed, cancelled)

    # ------------------------------------------------------------------ step 2: build the request
    def _earlier_topics(self, sid):
        """The matched section IDs of each user turn so far, oldest first."""
        if not sid:
            return []
        rows = self.conn_for(sid).execute(
            "SELECT t.id, p.context_id FROM turns t LEFT JOIN turn_topics p ON p.turn_id = t.id AND p.state = 'matched' "
            "WHERE t.session_id = ? AND t.role = 'user' ORDER BY t.seq", (sid,))
        topics = {}
        for r in rows:
            topics.setdefault(r["id"], set()).update({r["context_id"]} - {None})
        return list(topics.values())

    def _delivered(self, sid):
        """The records the provider conversation already has, or may have."""
        if not sid:
            return set()
        return {ref for r in self.conn_for(sid).execute(
            "SELECT outbound_text FROM turns WHERE session_id = ? AND role = 'user' AND route = 'remote' AND "
            "remote_state != '' AND outbound_text IS NOT NULL", (sid,))
            for ref in json.loads(r["outbound_text"]).get("refs", [])}

    def _match_sections(self, text, contexts, earlier, helper, ran, mode):
        """(sections to include, topics to remember, notice)."""
        allowed = {c["id"]: c for c in contexts}
        follow = [i for i in (earlier[-1] if earlier else ()) if i in allowed] if recall.is_follow_up(text) else []
        if "tagging" in ran:
            if "tagging" not in helper:
                return [], [], ("The sub-agent couldn't match this message to your contexts, so it is answered "
                                "without background.")
            found = helper["tagging"] or follow
            return [allowed[i] for i in found if i in allowed], found, ""
        if mode == "none":
            return [], [], ""
        return contexts, recall.name_matches(text, contexts) or follow, ""

    def _continue_remote(self, text, origin, helper, ran):
        """Builds the main request from what the helpers found (`helper`: purpose -> result, `ran`: the purposes
        that were tried), then asks for review or sends it."""
        cur, sid = self.current, self.current.id
        provider_id = self.session_provider_id()
        yap = cur.mode == "yapping"
        danger = safety.danger_cue(text)
        flags = {f for f, hit in (("danger", danger), ("medical", safety.medical_request(text))) if hit}
        contexts = self.selected_contexts()
        history = self._history_for_provider(sid) if sid else []
        turn_id = db.new_id()
        turn_ref = f"T-{turn_id[:12]}"
        web = not danger and (yap or self.pref("web_search_reflection") == "1")
        topics, included, notice = [], [], ""
        if yap:
            ctx = [{**c, "refs": (f"body:{c['id']}@{c['version']}",)} for c in contexts]
            request = remote_request.build_yapping(cur.settings, flags, turn_ref, text, ctx, history)
            app = {"route": router.Route().to_json(), "mode": "yapping"}
        elif danger:      # nothing but the message: no background, goals, requests for Dot or web search
            request = remote_request.build(cur.settings, flags, turn_ref, text, [], [], history)
            app = {"route": router.Route().to_json()}
        else:
            mode = self.helper_mode()
            earlier, delivered = self._earlier_topics(sid), self._delivered(sid)
            included, topics, notice = self._match_sections(text, contexts, earlier, helper, ran, mode)
            past = recall.about_past(text)
            picked = recall.select([{
                "context": c, "level": recall.level(c["id"], earlier, text) if past or c["id"] in topics else 1,
                "entries": personal_repo.history(self.store, c), "overview": personal_repo.overview(self.store, c)}
                for c in included], text, delivered)
            ctx = [{**p.context, "body": p.text, "refs": p.refs} for p in picked]
            catalog, every_goal = self.request_catalog()
            r = helper.get("routing") or router.rules(text, explicit_only=True)
            if r.goals:   # the change may concern any goal, and a new goal needs the names of the sections
                goals = self.goal_details([g["goal"] for g in every_goal])
                ctx += [{**c, "body": "(name only)", "refs": ()} for c in contexts if c not in included]
            else:
                linked = goals_repo.goals_for_contexts(self.store, [c["id"] for c in included]) if contexts \
                    else [] if mode == "none" else self.goals_in_view()
                goals = remote_request.relevant_goals(self.goal_details(linked), text)
            request = remote_request.build(cur.settings, flags, turn_ref, text, ctx, goals, history,
                                           self._mental_excerpts(text, origin, delivered))
            request = request.with_app(router.task_text(r, review_dot=origin == "pc"))
            app = {"route": r.to_json()}
        app.update(origin=origin, web=web)
        dest = self.destination(provider_id)
        review = remote_request.needs_review(self.session_consent(), dest, request.sources())
        self.prepared = PreparedSend(cur, text, turn_id, provider_id, request, review, app, origin, dest, topics,
                                     [c["id"] for c in included], notice)
        if review:
            self.listener(self._event("remote_review", cur.id, {"origin": origin}))
        else:
            result = self._commit_remote(self.prepared, request)
            self.listener(self._event("remote_sent", self.current.id, {**result, "origin": origin}))

    def _mental_excerpts(self, text, origin, delivered):
        """Recent check-ins, only when sharing is on and the user asks about their mental state or picked them for
        this message. They are always reviewed; safety notes are never among them."""
        if origin != "pc" or self.pref("mental_share") != "1" or \
                not (self.current.share_mental or recall.about_mental_state(text)):
            return ()
        found = [(f"mental:{e['id']}@{e['version']}", mental_repo.excerpt(e))
                 for e in mental_repo.recent_for_sharing(self.store, date.today().isoformat())]
        return [(ref, line) for ref, line in found if ref not in delivered]

    def _history_for_provider(self, sid):
        """Turns the provider has not seen yet: everything after the last remote turn it answered."""
        turns = [t for t in srepo.list_turns(self.conn_for(sid), sid)
                 if t["role"] != "assistant" or t["delivery"] == "reply"]
        last = max((i for i, t in enumerate(turns) if t["route"] == "remote" and t["remote_state"] == "sent"),
                   default=-1)
        unseen = [t for t in turns[last + 1:] if t["route"] != "remote" or t["role"] != "user"
                  or t["remote_state"] == ""]
        if last >= 0:   # replies to remote turns were produced by the provider itself
            unseen = [t for t in unseen if not (t["role"] == "assistant" and t["route"] == "remote")]
        selected, _ = select_recent_turns(unseen, REMOTE_HISTORY_TOKENS)
        return selected

    # ------------------------------------------------------------------ step 3: the user's decision
    def prepared_request(self):
        return self.prepared.request if self.prepared else None

    def approve_remote(self, request=None):
        """Sends the prepared turn with the (possibly edited or reduced) request the user approved. A section
        removed on the PC is also left out of the rest of the session."""
        p = self.prepared
        if p is None or p.session_key is not self.current:
            raise ValueError("nothing is waiting to be sent")
        request = request or p.request
        result = self._commit_remote(p, request, approved=True)
        return result

    def decline_remote(self):
        """Nothing is sent and nothing new is stored; the draft stays in the composer."""
        self.prepared = None

    def _commit_remote(self, p, request, approved=False):
        self.prepared = None
        sid = self._ensure_row()
        conn = self.conn_for(sid)
        if approved:
            old = self.session_consent()
            sources = request.sources() | (set(old.get("sources", []))
                                           if old.get("destination") == p.destination else set())
            self._save_consent({**old, **remote_request.consent_record(p.destination, sources)})
        outbound = json.dumps({"provider": p.provider_id, "effort": p.destination["effort"],
                               "request": request.render(), "labels": request.labels, "app": p.app,
                               "refs": request.refs()})
        tid = srepo.add_turn(conn, sid, "user", p.text, self.current.settings.to_json(), "pending", route="remote",
                             outbound_text=outbound, turn_id=p.turn_id)
        removed = [i for i in p.sections if i not in request.context_ids()]
        with conn:
            conn.executemany("INSERT INTO turn_topics(turn_id, session_id, context_id, state) VALUES(?,?,?,?)",
                             [(tid, sid, i, "removed" if i in removed else "matched")
                              for i in dict.fromkeys([*p.topics, *removed])])
            # The calls made for this message since the last turn belong to it.
            conn.execute("UPDATE helper_calls SET turn_id = ? WHERE session_id = ? AND turn_id IS NULL AND "
                         "purpose IN (?, ?)", (tid, sid, *MESSAGE_PURPOSES))
        if p.origin == "pc":
            for i in removed:
                self.unselect_context(i)
        self.current.share_mental = False
        srepo.set_draft(conn, sid, "")
        self._send_remote(sid, tid)
        return {"turn_id": tid, "danger": safety.danger_cue(p.text), "notice": p.notice, "removed": removed}

    # ------------------------------------------------------------------ step 4: send over one conversation
    def _workdir(self, sid):
        path = os.path.join(self.data_dir, "remote", sid)
        os.makedirs(path, exist_ok=True)
        return path

    def _send_remote(self, sid, tid):
        conn = self.conn_for(sid)
        s = srepo.get_session(conn, sid)
        turn = conn.execute("SELECT * FROM turns WHERE id = ?", (tid,)).fetchone()
        outbound = json.loads(turn["outbound_text"])
        provider_id = outbound["provider"]
        app = outbound.get("app") or {}
        yap = app.get("mode") == "yapping"
        # Built at send time from the turn's own settings, so earlier sessions and retries get the current prompt.
        header = remote_request.header_for("yapping" if yap else "reflection",
                                           SessionSettings.from_json(turn["settings_json"]))
        state, conversation = s["provider_state"], s["provider_conversation"]
        if state == "blocked":
            raise ValueError("This session's remote conversation can't be continued.")
        if state != "none" and s["provider"] != provider_id:
            raise ValueError("This session already uses another provider.")
        spec = providers.spec(provider_id)
        first = state == "none"
        if first:
            conversation = str(uuid.uuid4()) if spec.client == "claude" else None
            srepo.set_provider(conn, sid, provider_id, conversation, "creating")
            state = "creating"
        adapter = self._adapter(provider_id)
        cwd = self._workdir(sid)
        srepo.set_turn_remote(conn, tid, "unknown")       # from here on the provider may receive it

        def remember(cid):
            if srepo.get_session(self.conn_for(sid), sid):
                srepo.set_provider(self.conn_for(sid), sid, provider_id, cid, "creating")

        def call(create, cid):
            # A yapping turn is plain conversation with no answer format. A retry repeats the same choices.
            with self.jobs.slots.hold(token_box[0]):
                return adapter.send(conversation_id=cid, create=create, prompt=outbound["request"],
                                    system=header, schema=None if yap else remote_request.REPLY_SCHEMA, cwd=cwd,
                                    token=token_box[0], timeout=REMOTE_TIMEOUT,
                                    on_conversation=lambda c: self.jobs.post(remember, c),
                                    web_search=app.get("web", True),
                                    effort=outbound.get("effort") or (LEGACY_YAPPING_EFFORT if yap else None))

        token_box = [None]

        def work(token):
            token_box[0] = token
            if state == "active":
                return call(False, conversation)
            if first or conversation is None:              # nothing can exist yet
                try:
                    return call(True, conversation)
                except providers.ProviderError as e:
                    if e.code != "exists" or conversation is None:
                        raise
                    return call(False, conversation)
            try:                                           # creating: the first send was never confirmed
                return call(False, conversation)
            except providers.ProviderError as e:
                if e.code != "continuation":
                    raise
                return call(True, conversation)            # it was never created: create it, same ID

        def done(result):
            self.pending = None
            c = self.conn_for(sid)
            if srepo.get_session(c, sid) is None:
                return
            srepo.set_provider(c, sid, provider_id, result.conversation_id, "active")
            r = router.Route.from_json(app.get("route"))
            try:
                # A yapping answer keeps only its text: no suggestions, and no Dot part (it was never routed).
                out = router.split(result.data, r, outbound["labels"], suggestions=not yap)
                out.answer = sanitize_reply(yapping.tidy_answer(out.answer) if yap else out.answer,
                                            REMOTE_YAPPING_CHARS if yap else REMOTE_REPLY_CHARS)
            except (proposals_mod.ProposalError, ReplyError):
                srepo.set_turn_delivery(c, tid, "unanswered")
                self.listener(self._event("reply_failed", sid, {"turn_id": tid, "code": "malformed"}))
                return
            if safety.unsafe_medical_reply(out.answer):
                out.answer, out.proposals = safety.MEDICAL_FALLBACK, []
            reply_id = srepo.add_turn(c, sid, "assistant", out.answer, turn["settings_json"], "reply", route="remote")
            srepo.set_turn_delivery(c, tid, "answered")
            srepo.set_turn_remote(c, tid, "sent")
            cards = self._dispatch(sid, reply_id, out, automatic=app.get("origin") == "phone")
            self.listener(self._event("reply", sid, {"turn_id": tid, "proposals": cards}))

        def failed(exc):
            self.pending = None
            c = self.conn_for(sid)
            if srepo.get_session(c, sid) is None:
                return
            code = exc.code if isinstance(exc, providers.ProviderError) else "failed"
            srepo.set_turn_delivery(c, tid, "unanswered")
            if code == "unavailable":
                srepo.set_turn_remote(c, tid, "")          # the client never started: nothing was sent
            if code == "continuation":
                srepo.set_provider(c, sid, provider_id, srepo.get_session(c, sid)["provider_conversation"], "blocked")
                self.current.route = "local" if self.current.id == sid else self.current.route
                srepo.set_route(c, sid, "local")
                self.listener(self._event("remote_blocked", sid))
            self.listener(self._event("reply_failed", sid, {"turn_id": tid, "code": code, "message": str(exc)}))

        def cancelled():
            self.pending = None
            c = self.conn_for(sid)
            if srepo.get_session(c, sid) is not None:
                srepo.set_turn_delivery(c, tid, "stopped")
            self.listener(self._event("reply_stopped", sid, {"turn_id": tid}))

        token = self.jobs.submit(work, done, failed, cancelled)
        self.pending = (sid, tid, token)

    # ------------------------------------------------------------------ what was sent
    def outbound_for(self, turn_id, session_id=None):
        """The exact request sent (or prepared) for a remote turn, for the preview."""
        sid = session_id or self.current.id
        row = self.conn_for(sid).execute("SELECT outbound_text FROM turns WHERE id = ?", (turn_id,)).fetchone()
        return json.loads(row["outbound_text"]) if row and row["outbound_text"] else None

    def last_outbound(self):
        sid = self.current.id
        if not sid:
            return None
        row = self.conn_for(sid).execute(
            "SELECT id FROM turns WHERE session_id = ? AND route = 'remote' AND role = 'user' ORDER BY seq DESC LIMIT 1",
            (sid,)).fetchone()
        return self.outbound_for(row["id"]) if row else None

    def remote_state(self):
        s = self.session()
        return {"provider": s["provider"], "state": s["provider_state"], "conversation": s["provider_conversation"]} \
            if s else {"provider": None, "state": "none", "conversation": None}
