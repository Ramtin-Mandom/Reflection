"""Application controller: the only owner of the reflection databases.

The UI sends typed intents (plain method calls) and renders plain text it gets back. Slow work (calls to the
agents, transcription, Slack) runs on background workers (`app/jobs.py`); its results come back through `Jobs.drain`
on the UI thread and are announced with `Event`s to the listener. No model runs on this computer except the speech
recognizer: without an agent the user can write, check in and edit everything.
Contexts, goals and milestones are in `app/planning.py`; section history and Mental State in
`app/record_flow.py`; the two AI roles in `app/agents.py`; remote-assisted turns in `app/remote_chat.py`;
dispatching the parts of an answer in `app/routing_flow.py` (with `app/router.py`); End session in `app/session_flow.py`;
patterns in `app/pattern_flow.py`; life experiments in `app/experiment_flow.py`.
"""
import json
import os
from dataclasses import dataclass, field

from app import approaches, backup, clock, contexts_repo, db, deletion, dictation, experiment_repo, export_data, export_format, memory_repo
from app import pattern_repo, personal_repo, providers, secret_store, slack_dot
from app import yapping
from app import sessions_repo as srepo
from app.agents import AgentsMixin
from app.domain import Depth, Feeling, SessionSettings
from app.dictation_flow import DictationMixin
from app.dot_flow import DotMixin, open_url
from app.experiment_flow import ExperimentMixin
from app.jobs import Jobs
from app.organize_flow import OrganizeMixin
from app.pattern_flow import PatternMixin
from app.people_flow import PeopleMixin
from app.planning import PlanningMixin
from app.proactive_flow import ProactiveMixin
from app.record_flow import RecordMixin
from app.remote_chat import RemoteChatMixin
from app.routing_flow import RoutingMixin
from app.second_take_flow import SecondTakeMixin
from app.select_flow import SelectMixin
from app.session_flow import SessionMixin
from app.timefmt import session_title

PREF_DEFAULTS = {"theme": "light", "text_scale": "100", "storage_default": "saved",
                 "sessions_hidden": "0", "progress_hidden": "0", "default_approach": approaches.DEFAULT_ID,
                 "mental_share": "0", "mental_record": "0", "mental_helper": "0", "web_search_reflection": "0",
                 "context_links": "0", "pattern_review": "0", "pattern_chat": "0", "pattern_investigate": "0",
                 "experiment_offers": "0", "experiment_chat": "0", "workflow_replies": "0", "quiet_hours": "",
                 "practice_offers": "0"}


@dataclass
class Event:
    kind: str           # reply, reply_failed, reply_stopped, session_review, review_ready, review_failed,
    #                     remote_review, remote_sent, remote_failed, remote_blocked, providers_checked,
    #                     helper_review, agent_tested, danger, pattern_progress, experiment_changed, visit_result
    session_id: str = ""
    data: dict = field(default_factory=dict)


@dataclass
class Current:
    """The session on screen. id is None until the first nonblank draft or turn."""
    persistence: str
    settings: SessionSettings
    id: str | None = None
    route: str = "local"                          # local or remote (remote-assisted)
    context_ids: list = field(default_factory=list)   # reusable contexts selected for this session
    mode: str = "formal"                          # formal (reflection) or yapping (app/yapping.py)
    consent: dict = field(default_factory=dict)   # what was approved, until the session has a row to keep it
    share_mental: bool = False                    # include recent Mental State check-ins in the next message


class Controller(PlanningMixin, RecordMixin, PeopleMixin, OrganizeMixin, AgentsMixin, SelectMixin, RemoteChatMixin,
                 SessionMixin, PatternMixin, ExperimentMixin, SecondTakeMixin, RoutingMixin, DotMixin, DictationMixin,
                 ProactiveMixin):
    def __init__(self, data_dir, listener=None, adapters=None, slack=None, secrets=None,
                 url_opener=None, audio=None, transcriber=None):
        os.makedirs(data_dir, exist_ok=True)
        self.data_dir = data_dir
        self.db_path = os.path.join(data_dir, "reflection.db")
        self.store = db.connect(self.db_path)
        self.mem = db.connect(":memory:")
        self.jobs = Jobs()
        self.listener = listener or (lambda event: None)
        self.pending = None   # (session_id, user_turn_id, token) for the reply in flight
        self.processing = {}          # sid -> Processing: an End session under way (app/session_flow.py)
        self.adapter_factory = adapters or providers.adapter_for
        self.provider_status = {}     # provider ID -> Availability, filled by check_providers()
        self.preparing = None         # cancel token while a remote turn is being routed
        self.prepared = None          # a remote turn waiting for the user's approval
        self.helper_prepared = None   # sub-agent jobs waiting for the user's permission (app/agents.py)
        self.testing = None           # cancel token of a connection test
        self.pending_commits = {}     # session-only chats: sid -> (revision, Draft) waiting to be saved
        # Send to Dot (app/dot_flow.py): Slack client factory, Credential Manager, link opener, the send in progress
        self.slack_factory = slack or slack_dot.SlackClient
        self.secrets = secrets or secret_store.default_store()
        self.url_opener = url_opener or open_url
        self.dot_sending = set()      # dot_message card IDs being posted to Slack
        # Dictation (app/dictation_flow.py): microphone layer, transcriber, the dictation in progress
        self._audio_backend, self._audio_factory = None, audio or dictation.SoundDeviceBackend
        self.transcriber_factory = transcriber or dictation.Transcriber
        self._speech = None
        self.speech_install = None
        self.dictation = None
        # Life experiments (app/experiment_flow.py): summaries under way, the page a chat opened, and what it brings back
        self.experiment_jobs, self.visit, self.visit_results = {}, None, []
        self.practice, self.practice_results, self.practice_invites = None, [], {}
        self.current = self._blank_current()
        self._proactive_temporary_scope = db.new_id()
        self._start_experiments()

    def _event(self, kind, session_id=None, data=None):
        return Event(kind, session_id or "", data or {})

    # ------------------------------------------------------------------ preferences
    def pref(self, key):
        row = self.store.execute("SELECT value FROM prefs WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else PREF_DEFAULTS.get(key, "")

    def set_pref(self, key, value):
        with self.store:
            self.store.execute("INSERT INTO prefs(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE "
                               "SET value = excluded.value", (key, str(value)))

    def default_approach(self):
        """The approach new sessions start with (Settings -> Sessions). Unknown saved IDs fall back."""
        return approaches.resolve(self.pref("default_approach")).id

    def set_default_approach(self, approach_id):
        """Changes the default for new sessions. A session that has not been written yet is still new, so it
        follows the change; a started session keeps its own approach."""
        if not approaches.is_known(approach_id):
            raise ValueError(f"unknown reflection approach: {approach_id!r}")
        self.set_pref("default_approach", approach_id)
        if self.current.id is None:
            self.current.settings = self.current.settings.replace(approach=approach_id)

    def _blank_current(self, persistence=None):
        return Current(persistence or self.pref("storage_default"), SessionSettings(approach=self.default_approach()))

    # ------------------------------------------------------------------ helpers
    def conn_for(self, session_id):
        """The database holding a session: the in-memory one for session-only chats."""
        if session_id and self.mem.execute("SELECT 1 FROM sessions WHERE id = ?", (session_id,)).fetchone():
            return self.mem
        return self.store

    def _conn_for_persistence(self, persistence):
        return self.mem if persistence == "session_only" else self.store

    def session(self, session_id=None):
        sid = session_id or self.current.id
        if not sid:
            return None
        return srepo.get_session(self.conn_for(sid), sid)

    def turns(self, session_id=None):
        sid = session_id or self.current.id
        return srepo.list_turns(self.conn_for(sid), sid) if sid else []

    def list_sessions(self):
        rows = srepo.list_sessions(self.mem) + srepo.list_sessions(self.store)
        rows.sort(key=lambda s: (s["updated_utc"], s["created_utc"]), reverse=True)
        return rows

    def _all_titles(self):
        return srepo.titles(self.store) + srepo.titles(self.mem)

    # ------------------------------------------------------------------ sessions
    def new_session(self, persistence=None):
        self._leave_current()
        self.current = self._blank_current(persistence)
        self._proactive_temporary_scope = db.new_id()
        return self.current

    def open_session(self, session_id):
        self._leave_current()
        self._proactive_temporary_scope = session_id
        s = srepo.get_session(self.conn_for(session_id), session_id)
        if s is None:
            raise KeyError(session_id)
        mode = s.get("mode") or "formal"
        settings = SessionSettings(Feeling(s["feeling"]) if s["feeling"] else None, Depth(s["depth"]),
                                   approaches.resolve(s["approach"]).id,
                                   yapping.resolve(s.get("yap_style")).id if mode == "yapping" else None)
        self.current = Current(s["persistence"], settings, s["id"], mode=mode)
        ids = json.loads(s.get("context_ids") or "[]")
        self.current.context_ids = [c["id"] for c in contexts_repo.get_many(self.store, ids)]
        self.current.route = "remote" if s.get("route") == "remote" and s.get("provider_state") != "blocked" else "local"
        return s

    def audio(self):
        """The microphone layer, created on first use (importing PortAudio costs startup time)."""
        if self._audio_backend is None:
            self._audio_backend = self._audio_factory()
        return self._audio_backend

    def _leave_current(self):
        self.suspend_practice()
        self.cancel_dictation()                       # a transcript never lands in another session
        self.prepared = self.helper_prepared = None
        sid = self.current.id
        if sid and (self.pending is None or self.pending[0] != sid):
            if srepo.discard_if_empty(self.conn_for(sid), sid):
                self.current.id = None
        if self.current.persistence == "session_only" and self.current.id is None:
            self._discard_temporary_followups(self._proactive_temporary_scope)

    def set_persistence(self, persistence):
        """Storage can be chosen only before the session has a row."""
        if self.current.id is not None:
            raise ValueError("storage is fixed once a session has content")
        if persistence not in ("saved", "session_only"):
            raise ValueError(persistence)
        self.current.persistence = persistence

    def set_mode(self, mode):
        """Formal or yapping. Like storage, the mode can be chosen only before the session has a row."""
        if self.current.id is not None:
            raise ValueError("the mode is fixed once a session has content")
        if mode not in yapping.MODES:
            raise ValueError(f"unknown session mode: {mode!r}")
        self.current.mode = mode
        style = yapping.DEFAULT_STYLE if mode == "yapping" else None
        self.current.settings = self.current.settings.replace(style=style)

    def _ensure_row(self):
        if self.current.id is None:
            if self.current.mode != "yapping" and self.helper_mode() == "directory":
                self.set_helper_mode("directory")     # it keeps the choice it started with
            conn = self._conn_for_persistence(self.current.persistence)
            title = session_title(clock.now(), self._all_titles())
            sid = srepo.create_session(conn, title, self.current.persistence, self.current.mode)
            s = self.current.settings
            srepo.update_settings(conn, sid, s.feeling.value if s.feeling else None, s.depth.value, s.approach)
            if s.style:
                srepo.set_yap_style(conn, sid, s.style)
            srepo.set_route(conn, sid, self.current.route)
            srepo.set_context_ids(conn, sid, self.current.context_ids)
            if self.current.consent:
                srepo.set_consent(conn, sid, self.current.consent)
            self.current.id = sid
            if conn is self.mem:
                with conn:
                    conn.execute("UPDATE proactive_followups SET scope = ? WHERE scope = ?",
                                 (sid, self._proactive_temporary_scope))
                self._proactive_temporary_scope = sid
        return self.current.id

    def set_draft(self, text, *, desktop_edit=False):
        """Autosaves the composer. The first nonblank draft creates a resumable Draft row; clearing the
        text before the first turn removes it again. Returns True if the history list changed."""
        sid = self.current.id
        if sid is None:
            if not text.strip():
                return False
            sid = self._ensure_row()
            srepo.set_draft(self.conn_for(sid), sid, text)
            return True
        conn = self.conn_for(sid)
        edited = srepo.set_draft(conn, sid, text, touch=desktop_edit)
        s = srepo.get_session(conn, sid)
        if s and s["state"] == "draft" and not text.strip():
            if srepo.discard_if_empty(conn, sid):
                self.current.id = None
                return True
        return desktop_edit and edited

    def set_settings(self, feeling=None, depth=None, approach=None, style=None):
        """Changes the current session's controls. They apply from the next message sent; a reply already
        being prepared keeps the settings captured with its turn. `approach` is an ID from app.approaches;
        `style` an ID from app.yapping, for yapping sessions only."""
        if approach is not None and not approaches.is_known(approach):
            raise ValueError(f"unknown reflection approach: {approach!r}")
        if style is not None:
            if self.current.mode != "yapping":
                raise ValueError("only yapping sessions have a style")
            if not yapping.is_known(style):
                raise ValueError(f"unknown yapping style: {style!r}")
        changes = {k: v for k, v in (("feeling", feeling), ("depth", depth), ("approach", approach),
                                     ("style", style)) if v}
        self.current.settings = self.current.settings.replace(**changes)
        if self.current.id:
            s = self.current.settings
            conn = self.conn_for(self.current.id)
            srepo.update_settings(conn, self.current.id, s.feeling.value if s.feeling else None, s.depth.value,
                                  s.approach)
            if s.style:
                srepo.set_yap_style(conn, self.current.id, s.style)

    def rename(self, session_id, title):
        srepo.rename_session(self.conn_for(session_id), session_id, title)

    # ------------------------------------------------------------------ turns and replies
    def write_journal(self, text):
        """Saves an entry with no model reply (always available, also offline)."""
        text = text.strip()
        if not text:
            return None
        sid = self._ensure_row()
        conn = self.conn_for(sid)
        tid = srepo.add_turn(conn, sid, "journal", text, self.current.settings.to_json(), "journal")
        srepo.set_draft(conn, sid, "")
        return tid

    def retry(self, turn_id):
        """Asks again for the same turn. A remote turn is resent with the exact request approved before,
        in the same provider conversation and with the same turn reference."""
        sid = self.current.id
        if self.pending is not None or self.preparing is not None:
            raise RuntimeError("a reply is already being prepared")
        conn = self.conn_for(sid)
        row = conn.execute("SELECT route FROM turns WHERE id = ?", (turn_id,)).fetchone()
        if row["route"] != "remote":
            raise ValueError("This message was written for the model on this computer, which Reflection no longer uses. "
                             "Edit it to send it to your main agent.")
        srepo.set_turn_delivery(conn, turn_id, "pending")
        try:
            self._send_remote(sid, turn_id)
        except ValueError:
            srepo.set_turn_delivery(conn, turn_id, "unanswered")
            raise

    def edit_failed(self, turn_id):
        """Takes an unanswered message back into the composer. Returns its text."""
        conn = self.conn_for(self.current.id)
        row = conn.execute("SELECT text, delivery, route, remote_state FROM turns WHERE id = ?", (turn_id,)).fetchone()
        if row is None or row["delivery"] not in ("unanswered", "stopped"):
            raise ValueError("only an unanswered message can be edited")
        if row["route"] == "remote" and row["remote_state"] == "unknown":
            raise ValueError("This message may already have reached the provider. Retry it, so it is answered once.")
        with conn:
            conn.execute("DELETE FROM turns WHERE id = ?", (turn_id,))
        return row["text"]

    def stop(self):
        if self.pending:
            self.pending[2].cancel()
        if self.preparing:
            self.preparing.cancel()

    # ------------------------------------------------------------------ memory from earlier versions
    # Approved memory came from the item-by-item review of 0.1 and early 0.2. It is no longer used as context
    # or created, but stays viewable, deletable and exportable.
    def memories(self):
        return memory_repo.list_memories(self.store)

    def edit_memory(self, memory_id, text):
        memory_repo.update_memory_text(self.store, memory_id, text)

    def delete_memory(self, memory_id):
        memory_repo.delete_memory(self.store, memory_id)

    # ------------------------------------------------------------------ privacy and storage
    def deletion_preview(self, session_id):
        return deletion.preview(self.store, self.conn_for(session_id), session_id)

    def delete_session(self, session_id, keep_derived=False):
        self.clear_practice(session_id)
        if self.pending and self.pending[0] == session_id:
            self.pending[2].cancel()
        self._drop_processing(session_id)
        self.pending_commits.pop(session_id, None)
        self._forget_experiment_session(session_id)
        deletion.delete_session(self.store, self.conn_for(session_id), session_id, keep_derived)
        self._discard_temporary_followups(session_id)
        if self.current.id == session_id:
            self.current = self._blank_current()
            self._proactive_temporary_scope = db.new_id()

    def export(self, path, fmt):
        data = export_data.collect(self.store)
        data["personal"] = personal_repo.collect(self.store)
        data["patterns"] = pattern_repo.collect(self.store)
        data["experiments"] = experiment_repo.collect(self.store)
        stamp = db.utc_now()
        text = export_format.to_json(data, stamp) if fmt == "json" else export_format.to_markdown(data, stamp)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def backup(self, path):
        backup.backup_to(self.store, path)

    def stage_restore(self, path):
        return backup.stage_restore(path, self.db_path)

    def apply_restore(self, staged):
        self.clear_practice()
        if self.pending:
            self.pending[2].cancel()
        for sid in list(self.processing):
            self._drop_processing(sid)
        self._drop_pattern_work()
        self._drop_experiment_work()
        self.store.close()
        backup.replace(staged, self.db_path)
        self.store = db.connect(self.db_path)
        self.current = self._blank_current()
        self._proactive_temporary_scope = db.new_id()
        self._start_experiments()

    def has_unsaved_session_only(self):
        return bool(srepo.list_sessions(self.mem) or experiment_repo.listed(self.mem))

    def shutdown(self):
        self.clear_practice()
        self.cancel_dictation()
        tokens = [t for t in (self.pending[2] if self.pending else None, self.preparing, self.testing,
                              *(p.token for p in self.processing.values()),
                              *(x.token for x in (self.pattern_run, self.investigation) if x)) if t]
        self._drop_experiment_work()
        self.jobs.shutdown(tokens)
        self._leave_current()
        self.store.close()
        self.mem.close()
