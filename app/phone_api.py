"""Phone access: what a logged-in phone may do with the reflection data, as controller intents.

Every method runs on the UI thread (the HTTP server hands requests over through `phone_server.Bridge`), so the
controller stays the only owner of the database and its state. The phone sees saved sessions only: session-only
chats stay on the PC. It can read a session's transcript, talk in it, change its feeling, depth and contexts and
reflection approach, stop a reply, End session (the user then reviews on the PC what the sub-agent reads, as
always), undo that commit's changes and continue a finished session. It can read contexts and active goals, tick
milestones, and change the default approach for new sessions.

It also acts on the cards a routed reply leaves (goal and context changes, notes, notices: accept, dismiss or
close; a note's text can be edited and a new goal given contexts first; other adjustments stay on the PC; a
message for Dot is only shown), renames sessions, adds goals, milestones, notes and contexts, edits contexts and
completes goals whose milestones are all met. Deleting, exports, backups and every setting that holds credentials
stay on the PC.

The phone and the PC window are one user's two views of the same chat: when the phone talks in a session, the PC
switches to it. Replies come from the main agent (route "remote"). Earlier phone apps can still ask for the
route "local", which was a model on the PC: that is refused with an explanation before anything changes, and
never turned into a remote request. For a remote turn the PC builds the request and, when it needs review
(`remote_request.needs_review`), hands the exact request to the phone, which approves it (optionally without
some blocks) or declines it. Then the PC sends it to the provider and stores the answer as usual. Nothing
reaches the provider without that approval or an earlier one for the same destination and sources.

Errors: ValueError is a bad request, KeyError an unknown session, RuntimeError a conflict (something is
already in progress).
"""
import json

from datetime import date

from app import approaches, contexts_repo, goals_repo, proposals, providers, safety, session_commit, yapping
from app import sessions_repo as srepo
from app.domain import Depth, Feeling

MAX_MESSAGE = 8000
MAX_TEXT = 4000                   # a note, a context's text, a goal's outcome
REQUESTED = "You asked for this."
NO_LOCAL = ("Reflection no longer runs a model on the PC, so nothing was sent. For a reply, choose Remote under "
            "“Replies from”, or write without a reply on the PC.")
REVIEW_ON_PC = "Open Session summary on the PC to finish: you review there what the sub-agent reads."


class PhoneApi:
    def __init__(self, ctl, before_switch=None, settings_changed=None):
        self.ctl = ctl
        self.before_switch = before_switch or (lambda: None)   # the PC window saves its composer draft
        self.settings_changed = settings_changed or (lambda: None)   # the PC window redraws Settings
        self.review_failed = {}                                 # session ID -> code of the failed summary
        self.remote_error = {}                                  # session ID -> why a phone remote send failed

    def on_event(self, event):
        """Called with every controller event (on the UI thread)."""
        if event.kind == "remote_failed" and event.data.get("origin") == "phone":
            self.remote_error[event.session_id] = event.data.get("message", "The request wasn't sent.")
        elif event.kind in ("remote_review", "remote_sent"):
            self.remote_error.pop(event.session_id, None)
        if event.kind == "review_failed":
            self.review_failed[event.session_id] = event.data.get("code", "failed")
        elif event.kind in ("review_ready", "session_review"):
            self.review_failed.pop(event.session_id, None)

    # ------------------------------------------------------------------ reading
    def list_sessions(self):
        return [{"id": s["id"], "title": s["title"], "state": s["state"], "updated_utc": s["updated_utc"],
                 "summary": s["summary"] or "", "mode": s.get("mode") or "formal"}
                for s in srepo.list_sessions(self.ctl.store) if s["state"] != "draft"]

    def _saved(self, sid):
        s = srepo.get_session(self.ctl.store, sid) if isinstance(sid, str) else None
        if s is None or s["persistence"] != "saved":
            raise KeyError(sid)
        return s

    def _busy(self, sid):
        ctl = self.ctl
        return bool((ctl.pending and ctl.pending[0] == sid)
                    or (ctl.preparing is not None and ctl.current.id == sid))

    def session_view(self, sid):
        s = self._saved(sid)
        turns = [{"id": t["id"], "seq": t["seq"], "role": t["role"], "text": t["text"], "delivery": t["delivery"],
                  "created_utc": t["created_utc"], "route": t["route"]}
                 for t in srepo.list_turns(self.ctl.store, sid)]
        review = None
        if s["state"] == "ended":
            if sid in self.review_failed:
                review = "failed"
            else:
                p = self.ctl.processing_for(sid)
                review = "drafting" if p is not None and p.state == "running" else "waiting"
        commit = None
        c = session_commit.latest(self.ctl.store, sid) if s["state"] == "reviewed" else None
        if c is not None:
            rec = c["record"]
            sections = session_commit.details(self.ctl.store, self.ctl.store, c)["sections"]
            commit = {"summary": c["summary"], "contexts": [x["name"] for x in sections],
                      "notes": len(rec.get("notes", [])), "milestones": len(rec.get("milestones", [])),
                      "undone": bool(c["undone_utc"])}
        return {"session": {"id": s["id"], "title": s["title"], "state": s["state"], "feeling": s["feeling"],
                            "depth": s["depth"], "approach": s["approach"], "updated_utc": s["updated_utc"],
                            "context_ids": json.loads(s.get("context_ids") or "[]"),
                            "mode": s.get("mode") or "formal",
                            "style": yapping.resolve(s.get("yap_style")).id if s.get("mode") == "yapping" else None,
                            "route": s.get("route") or "local"},
                "turns": turns, "busy": self._busy(sid), "review": review, "commit": commit,
                "remote": self._remote_view(sid), "cards": self._cards(sid)}

    # ------------------------------------------------------------------ cards under replies
    def _cards(self, sid):
        """The pending cards of a session (and messages for Dot, which stay shown), as the PC shows them."""
        ctl = self.ctl
        out = []
        for p in proposals.list_chat_proposals(ctl.conn_for(sid), sid, ("pending", "accepted")):
            if p["status"] != "pending" and p["kind"] != proposals.DOT_KIND:
                continue
            info = ctl.describe_proposal(p)
            kind, pl = p["kind"], p["payload"]
            requested = pl.get("reason") == REQUESTED
            card = {"id": p["id"], "turn_id": p["turn_id"], "kind": kind, "title": info["title"],
                    "detail": info["detail"], "stale": bool(info["stale"]), "requested": requested,
                    "why": pl["reason"] if pl.get("reason") and not requested else "",
                    "accept": None, "dismiss": None, "confirm": None, "editable_text": None,
                    "needs_contexts": False, "dot_state": None}
            if kind == proposals.DOT_KIND:
                card["dot_state"] = ctl.dot_card_state(p) or ("not_set_up" if ctl.dot_destination() is None
                                                              else "not_sent")
                if p["status"] == "pending" and card["dot_state"] in ("not_sent", "not_set_up"):
                    card["dismiss"] = "Dismiss"
            elif kind in proposals.CARD_KINDS:
                card["accept"] = "OK"
            else:
                card["accept"], card["dismiss"] = self._card_labels(kind, pl, requested)
                if kind == "goal_delete":
                    card["confirm"] = f"{info['title']}?\n\n{info['detail']}"
                if kind == "goal_note":
                    card["editable_text"] = pl.get("text", "")
                if kind == "goal_new" and not pl.get("context_ids"):
                    card["needs_contexts"] = True
            out.append(card)
        return out

    @staticmethod
    def _card_labels(kind, pl, requested):
        accept = {"context_update": "Add to context", "goal_new": "Accept", "goal_update": "Accept change",
                  "goal_complete": "Complete goal", "goal_delete": "Delete goal…", "goal_note": "Save note"}.get(kind)
        if kind == "milestone_status":
            accept = "Confirm" if pl.get("status") == "met" else "Mark not done"
        elif kind == "goal_status":
            accept = {"active": "Resume goal", "paused": "Pause goal", "closed": "Close goal"}.get(pl.get("status"))
        dismiss = "Not yet" if kind == "milestone_status" and pl.get("status") == "met" else (
            "Cancel" if requested else "Dismiss")
        return accept, dismiss

    def card_action(self, sid, card_id, action, text=None, context_ids=None):
        """Accepts, dismisses or closes a card under a reply of this session, as its buttons do on the PC.
        A note can be saved with edited text, and a new goal without contexts gets them here. Returns
        {"goal_ready": a goal whose milestones are now all met, or None}."""
        self._saved(sid)
        if action not in ("accept", "dismiss"):
            raise ValueError("The action is accept or dismiss.")
        ctl = self.ctl
        row = proposals.get_chat_proposal(ctl.conn_for(sid), card_id) if isinstance(card_id, str) else None
        if row is None or row["session_id"] != sid:
            raise KeyError(card_id)
        if row["status"] != "pending":
            raise ValueError("This card was already handled.")
        kind = row["kind"]
        payload = None
        if text is not None:
            if kind != "goal_note" or action != "accept":
                raise ValueError("Only a note's text can be edited.")
            payload = {**row["payload"], "text": self._text(text, "The note", required=True)}
        if context_ids is not None:
            if kind != "goal_new" or action != "accept":
                raise ValueError("Only a new goal's contexts can be chosen here.")
            ids = self._context_ids(context_ids)
            if not ids:
                raise ValueError("Choose at least one context for this goal.")
            payload = {**row["payload"], "context_ids": ids}
        if kind == proposals.DOT_KIND and action == "accept":
            raise ValueError("A message for Dot is sent from the PC.")
        if ctl.current.id != sid:
            self._idle()
            self._make_current(sid)
        if action == "dismiss" or kind in proposals.CARD_KINDS:
            ctl.dismiss_proposal(card_id)
            return {"goal_ready": None}
        result = ctl.accept_proposal(card_id, payload)
        return {"goal_ready": result.get("goal_ready")}

    def _remote_view(self, sid):
        """Where a remote-assisted turn of this session stands: preparing, waiting for the phone's review
        (with the exact request), waiting for review on the PC, or nothing; plus the last failure."""
        ctl = self.ctl
        spec = providers.spec(ctl.session_provider_id(sid))
        out = {"state": None, "provider": spec.label if spec else "", "request": None,
               "error": self.remote_error.get(sid)}
        if spec:
            out["provider"] = providers.describe(spec, ctl.main_effort(spec.id))
        p = ctl.prepared
        if ctl.current.id != sid:
            return out
        if ctl.preparing is not None:
            out["state"] = "preparing"
        elif p is not None and p.session_key is ctl.current:
            if p.origin == "phone":
                out["state"] = "review"
                out["request"] = {"text": p.request.render(), "sections": [
                    {"key": x.key, "title": x.title, "text": x.text, "removable": x.removable}
                    for x in p.request.sections]}
            else:
                out["state"] = "review_on_pc"
        elif ctl.helper_prepared is not None:
            out["state"] = "review_on_pc"
        return out

    # ------------------------------------------------------------------ acting
    def _idle(self):
        ctl = self.ctl
        if ctl.pending is not None or ctl.preparing is not None:
            raise RuntimeError("A reply is already being prepared. Wait for it or stop it.")
        if ctl.prepared is not None or ctl.helper_prepared is not None:
            raise RuntimeError("A remote request is waiting for review. Send or cancel it first.")

    def _make_current(self, sid):
        """Switches the PC to this session (None: a new saved one)."""
        ctl = self.ctl
        if sid is not None and ctl.current.id == sid:
            return
        if ctl.prepared is not None or ctl.helper_prepared is not None:
            raise RuntimeError("A remote message is waiting for your review on the PC.")
        self.before_switch()
        if sid is None:
            ctl.new_session("saved")
        else:
            ctl.open_session(sid)

    @staticmethod
    def _settings(feeling, depth, approach=None):
        if approach is not None and not (isinstance(approach, str) and approaches.is_known(approach)):
            raise ValueError("Unknown reflection approach.")
        try:
            return (Feeling(feeling) if feeling is not None else None,
                    Depth(depth) if depth is not None else None, approach)
        except ValueError:
            raise ValueError("Unknown feeling or depth.") from None

    def _context_ids(self, context_ids):
        if context_ids is None:
            return None
        if not isinstance(context_ids, list) or not all(isinstance(c, str) for c in context_ids):
            raise ValueError("Contexts must be a list of IDs.")
        known = {c["id"] for c in self.ctl.contexts()}
        if any(c not in known for c in context_ids):
            raise ValueError("One of those contexts no longer exists.")
        return list(dict.fromkeys(context_ids))

    def _apply_contexts(self, wanted):
        ctl = self.ctl
        for cid in list(ctl.current.context_ids):
            if cid not in wanted:
                ctl.unselect_context(cid)
        for cid in wanted:
            ctl.select_context(cid)

    @staticmethod
    def _style(style):
        if style is not None and not (isinstance(style, str) and yapping.is_known(style)):
            raise ValueError("Unknown yapping style.")
        return style

    def send(self, sid, text, feeling=None, depth=None, context_ids=None, approach=None, mode=None, style=None,
             route=None):
        """A message in a session; sid None starts a new saved session, formal unless mode is "yapping". The PC
        prepares a request for the main agent: the result has "remote" True and no turn yet; the turn appears once
        the request is sent. A session that isn't remote-assisted gets no reply, and its text is never sent on."""
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Write a message first.")
        text = text.strip()
        if len(text) > MAX_MESSAGE:
            raise ValueError(f"Messages can be up to {MAX_MESSAGE} characters.")
        feeling, depth, approach = self._settings(feeling, depth, approach)
        style = self._style(style)
        context_ids = self._context_ids(context_ids)
        if mode is not None and (sid is not None or mode not in yapping.MODES):
            raise ValueError("A mode can only be chosen for a new session: formal or yapping.")
        yap = mode == "yapping"
        if sid is not None:
            s = self._saved(sid)
            if s["state"] in ("ended", "reviewed"):
                raise ValueError("This session has ended. Continue it to keep talking.")
            yap = s.get("mode") == "yapping"
        elif feeling is None and not yap:
            raise ValueError("Choose a feeling before the first message.")
        if style is not None and not yap:
            raise ValueError("Only yapping sessions have a style.")
        if route is not None and route not in ("local", "remote"):
            raise ValueError("The route is local or remote.")
        if (route or (s.get("route") if sid is not None else None) or "local") != "remote":
            raise ValueError(NO_LOCAL + (f"\n\n{safety.HELP_TEXT}" if safety.danger_cue(text) else ""))
        self._idle()
        self._make_current(sid)
        ctl = self.ctl
        if sid is None and yap:
            ctl.set_mode("yapping")
        if feeling or depth or approach or style:
            ctl.set_settings(feeling=feeling, depth=depth, approach=approach, style=style)
        if context_ids is not None:
            self._apply_contexts(context_ids)
        ctl.set_route("remote")                    # ValueError with the reason when it can't be used
        if ctl.current.settings.feeling is None and ctl.current.mode != "yapping":
            raise ValueError("Choose a feeling before the first message.")
        ctl.set_draft(text)                        # gives a new session its row, so the phone can follow it
        ctl.prepare_remote(text, origin="phone")
        return {"session_id": ctl.current.id, "turn_id": None, "danger": safety.danger_cue(text), "remote": True}

    def _phone_review(self, sid):
        self._saved(sid)
        ctl, p = self.ctl, self.ctl.prepared
        if p is None or p.origin != "phone" or p.session_key is not ctl.current or ctl.current.id != sid:
            raise ValueError("No remote request is waiting for the phone's review.")
        return p

    def approve(self, sid, remove=()):
        """Sends the waiting remote request as shown on the phone, without the blocks named in `remove`."""
        if not isinstance(remove, list) or not all(isinstance(k, str) for k in remove):
            raise ValueError("Name the blocks to leave out as a list.")
        request = self._phone_review(sid).request
        for key in remove:
            request = request.without(key)         # blocks that can't be removed (the message) stay
        result = self.ctl.approve_remote(request)
        return {"session_id": sid, "turn_id": result["turn_id"], "danger": result["danger"]}

    def decline(self, sid):
        """Nothing is sent; the message comes back to the phone's composer."""
        p = self._phone_review(sid)
        self.ctl.decline_remote()
        srepo.set_draft(self.ctl.conn_for(sid), sid, "")
        return {"text": p.text}

    def stop(self, sid):
        self._saved(sid)
        if self._busy(sid):
            self.ctl.stop()
        return {}

    def end(self, sid):
        """End session pauses the session and prepares the summary. Nothing is sent from here: the user reviews on the
        PC what the sub-agent reads, or writes the summary there. A yapping session is just closed."""
        s = self._saved(sid)
        if s["state"] == "reviewed":
            raise ValueError("This session is already saved.")
        if s["state"] == "draft":
            raise ValueError("There is nothing to end yet.")
        if s["state"] == "ended":
            p = self.ctl.processing_for(sid)
            if p is None or p.state in ("blocked", "stopped"):
                self.review_failed.pop(sid, None)
                self.ctl.start_draft(sid, s["revision"])
            if self.ctl.processing_for(sid) is not None:         # else there was nothing new to read: it is saved
                raise RuntimeError(REVIEW_ON_PC)
            return {}
        self._idle()
        self.review_failed.pop(sid, None)
        self._make_current(sid)
        self.ctl.end_session()
        return {}

    def set_options(self, sid, feeling=None, depth=None, context_ids=None, approach=None, style=None,
                    route=None):
        """Session options for an open session; they apply from the next message."""
        s = self._saved(sid)
        if s["state"] in ("ended", "reviewed"):
            raise ValueError("This session has ended. Continue it to change its options.")
        feeling, depth, approach = self._settings(feeling, depth, approach)
        if self._style(style) is not None and s.get("mode") != "yapping":
            raise ValueError("Only yapping sessions have a style.")
        context_ids = self._context_ids(context_ids)
        if route is not None and route not in ("local", "remote"):
            raise ValueError("The route is local or remote.")
        if self.ctl.current.id != sid:
            self._idle()
            self._make_current(sid)
        if feeling or depth or approach or style:
            self.ctl.set_settings(feeling=feeling, depth=depth, approach=approach, style=style)
        if context_ids is not None:
            self._apply_contexts(context_ids)
        if route is not None:
            self.ctl.set_route(route)              # ValueError with the reason when remote can't be used
        return {}

    def rename(self, sid, title):
        self._saved(sid)
        if not isinstance(title, str) or not title.strip():
            raise ValueError("Give the session a name.")
        self.ctl.rename(sid, title.strip()[:120])
        return {"title": title.strip()[:120]}

    def undo(self, sid):
        """Reverses the latest commit's changes to contexts and goals; the summary stays."""
        self._saved(sid)
        out = self.ctl.undo_commit(sid)
        return {"restored": out["restored"], "kept": out["kept"], "notes": out["notes"],
                "milestones": out["milestones"]}

    # ------------------------------------------------------------------ settings
    def settings(self):
        ctl = self.ctl
        return {"approaches": [{"id": a.id, "label": a.label, "term": a.term, "description": a.description}
                               for a in approaches.APPROACHES],
                "yapping_styles": [{"id": s.id, "label": s.label, "description": s.description}
                                   for s in yapping.STYLES],
                "default_approach": ctl.default_approach(),
                # What earlier phone apps show for the model on the PC, which no longer exists.
                "model": "", "models": [], "model_status": "unavailable",
                "remote": self._remote_settings()}

    def _remote_settings(self):
        """The remote provider chosen on the PC (Settings → AI agents) and whether it can be used."""
        ctl = self.ctl
        spec = providers.spec(ctl.remote_provider_id())
        if spec is None:
            return {"provider": "", "available": False,
                    "reason": "Choose the main agent on the PC under Settings → AI agents."}
        reason = ctl.role_block_reason("main", persistence="saved")
        return {"provider": providers.describe(spec, ctl.profile("main").effort), "available": not reason,
                "reason": reason}

    def set_settings(self, default_approach=None, model=None):
        """The default approach for new sessions. `model` is what earlier phone apps send to choose a local model."""
        ctl = self.ctl
        if default_approach is not None and not (isinstance(default_approach, str)
                                                 and approaches.is_known(default_approach)):
            raise ValueError("Unknown reflection approach.")
        if model is not None:
            raise ValueError("Reflection no longer runs a model on the PC. Agents are chosen there under Settings.")
        if default_approach is not None:
            ctl.set_default_approach(default_approach)
        self.settings_changed()
        return self.settings()

    # ------------------------------------------------------------------ contexts and goals
    def planning(self):
        ctl = self.ctl
        contexts = [{"id": c["id"], "name": c["name"], "body": c["body"], "updated_utc": c["updated_utc"],
                     "version": c["version"]} for c in ctl.contexts()]
        goals = []
        for d in ctl.goal_details(ctl.goals(include_closed=False)):
            g = d["goal"]
            goals.append({
                "id": g["id"], "title": g["text"], "outcome": g["outcome"], "status": g["status"],
                "pinned": bool(g["pinned"]), "context_ids": goals_repo.goal_context_ids(ctl.store, g["id"]),
                "milestones": [{"id": m["id"], "title": m["title"], "criteria": m["criteria"],
                                "met": m["status"] == "met"} for m in d["milestones"]],
                "notes": [{"id": n["id"], "kind": n["kind"], "note": n["note"], "date": n["entry_date"]}
                          for n in d["notes"]],
                "progress": {k: d["summary"][k] for k in ("met", "total", "all_met", "label")}})
        achievements = [{"id": g["id"], "title": g["text"], "outcome": g["outcome"],
                         "completed_utc": g["completed_utc"]} for g in ctl.achievements()]
        return {"contexts": contexts, "goals": goals, "achievements": achievements}

    def set_milestone(self, milestone_id, met):
        if not isinstance(met, bool):
            raise ValueError("Say whether the milestone is met.")
        m = goals_repo.get_milestone(self.ctl.store, milestone_id) if isinstance(milestone_id, str) else None
        if m is None:
            raise KeyError(milestone_id)
        summary = self.ctl.set_milestone_status(milestone_id, "met" if met else "open")
        return {k: summary[k] for k in ("met", "total", "all_met", "label")}

    @staticmethod
    def _text(value, what, required=False, limit=MAX_TEXT):
        if value is None and not required:
            return ""
        if not isinstance(value, str) or (required and not value.strip()):
            raise ValueError(f"{what} can't be empty.")
        if len(value) > limit:
            raise ValueError(f"{what} can be up to {limit} characters.")
        return value.strip()

    def _open_goal(self, goal_id):
        g = self.ctl.goal(goal_id) if isinstance(goal_id, str) else None
        if g is None:
            raise KeyError(goal_id)
        if g["status"] == "completed":
            raise ValueError("This goal is in Achievements.")
        return g

    def add_goal(self, title, outcome=None, context_ids=None, milestones=None):
        title = self._text(title, "The goal", required=True, limit=200)
        outcome = self._text(outcome, "The outcome")
        ids = self._context_ids(context_ids if context_ids is not None else [])
        if not ids:
            raise ValueError("Choose at least one context for this goal.")
        if milestones is None:
            milestones = []
        if not isinstance(milestones, list) or not all(isinstance(m, dict) for m in milestones):
            raise ValueError("Milestones must be a list.")
        clean = [{"title": self._text(m.get("title"), "A milestone", required=True, limit=200),
                  "criteria": self._text(m.get("criteria"), "How you'll know it's done", limit=400)}
                 for m in milestones]
        return {"goal_id": self.ctl.add_goal(title, ids, outcome=outcome, milestones=clean)}

    def add_milestone(self, goal_id, title, criteria=None):
        self._open_goal(goal_id)
        mid = self.ctl.add_milestone(goal_id, self._text(title, "A milestone", required=True, limit=200),
                                     self._text(criteria, "How you'll know it's done", limit=400))
        return {"milestone_id": mid}

    def add_note(self, goal_id, kind, text):
        self._open_goal(goal_id)
        if kind not in proposals.NOTE_KINDS:
            raise ValueError("A note is a note, progress or a setback.")
        pid = self.ctl.record_progress(goal_id, kind, self._text(text, "The note", required=True),
                                       date.today().isoformat())
        return {"note_id": pid}

    def complete_goal(self, goal_id):
        self._open_goal(goal_id)
        self.ctl.complete_goal(goal_id)          # ValueError unless every milestone is met
        return {}

    def add_context(self, name, body=None):
        if not isinstance(name, str):
            raise ValueError("A context needs a name.")
        return {"context_id": self.ctl.create_context(name, self._text(body, "The context's text"))}

    def edit_context(self, context_id, name=None, body=None, version=None):
        """Saves a context edited on the phone, refused when it changed on the PC since it was fetched."""
        if not isinstance(context_id, str) or self.ctl.context(context_id) is None:
            raise KeyError(context_id)
        if not isinstance(version, int) or isinstance(version, bool):
            raise ValueError("Say which version of the context was edited.")
        if name is not None and not isinstance(name, str):
            raise ValueError("A context needs a name.")
        body = None if body is None else self._text(body, "The context's text")
        try:
            new = self.ctl.update_context(context_id, name, body, expected_version=version)
        except contexts_repo.ContextConflict:
            raise RuntimeError("This context changed on the PC. Reload it and edit it again.") from None
        return {"version": new}

    def continue_session(self, sid):
        s = self._saved(sid)
        if s["state"] != "reviewed":
            raise ValueError("Only a finished session can be continued.")
        self.ctl.continue_session(sid)
        return {}
