"""Local desktop reminder intents and startup selection."""
from datetime import date, timedelta
import re

from app import clock, db, eligible, experiment_rules, goals_repo, proactive_repo as repo
from app import proposals, recall, router, safety, sessions_repo


class ProactiveMixin:
    def _proactive_scope(self, device=False):
        if device or self.current.persistence != "session_only":
            return self.store, ""
        return self.mem, self._proactive_temporary_scope

    def _discard_temporary_followups(self, scope):
        with self.mem:
            self.mem.execute("DELETE FROM proactive_followups WHERE scope = ?", (scope,))

    def reminder_sources(self):
        if self.current.persistence == "session_only":
            return []
        return [(g, goals_repo.list_milestones(self.store, g["id"]))
                for g in goals_repo.list_goals(self.store, include_closed=False) if g["status"] == "active"]

    def add_followup(self, question, day, milestone_id="", *, goal_id="", device=False):
        question = " ".join(question.split())
        if not question or len(question) > 500:
            raise ValueError("Enter a question of up to 500 characters.")
        day = self._reminder_day(day)
        conn, scope = self._proactive_scope(device)
        milestone = goals_repo.get_milestone(conn, milestone_id) if milestone_id else None
        if milestone_id and (not milestone or milestone["status"] != "open"):
            raise ValueError("Choose an open milestone.")
        gid = milestone["goal_id"] if milestone else goal_id
        if gid and not goals_repo.get_goal(conn, gid):
            raise ValueError("This goal is unavailable.")
        topic = milestone_id or question.casefold()
        identity = db.new_id()
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            prior = conn.execute(
                """SELECT id, state FROM proactive_followups WHERE scope = ? AND topic = ?
                   AND goal_id = ? AND planned_day = ? AND origin = 'requested' AND question = ?
                   AND state = 'open'""", (scope, topic, gid, day, question)).fetchone()
            conn.execute("DELETE FROM proactive_exclusions WHERE topic = ?", (topic,))
            if prior:
                return prior["id"]
            conn.execute(
                """INSERT INTO proactive_followups
                   (id, scope, question, due_day, planned_day, topic, milestone_id, goal_id, origin, changed_utc)
                   VALUES(?,?,?,?,?,?,?,?,'requested',?)""",
                (identity, scope, question, day, day, topic, milestone_id, gid, db.utc_now()))
        return identity

    def automatic_goal_topics(self):
        return {r["goal_id"] for r in self.store.execute("SELECT goal_id FROM proactive_topics")}

    def set_automatic_goal_topics(self, values):
        allowed = {g["id"] for g, _ in self.reminder_sources()}
        selected = set(values) & allowed
        with self.store:
            self.store.executemany("DELETE FROM proactive_topics WHERE goal_id = ?", [(gid,) for gid in allowed - selected])
            self.store.executemany("INSERT OR IGNORE INTO proactive_topics(goal_id) VALUES(?)",
                                   [(gid,) for gid in selected])

    def goal_followup_day(self, gid):
        row = self.store.execute("SELECT review_day FROM proactive_topics WHERE goal_id = ?", (gid,)).fetchone()
        return (row["review_day"] if row else None) or (self.goal(gid) or {}).get("target_date")

    def schedule_goal_followup(self, gid, day):
        day = self._reminder_day(day)
        if gid not in {g["id"] for g, _ in self.reminder_sources()}:
            raise ValueError("Choose an active goal from a saved conversation.")
        with self.store:
            self.store.execute("""INSERT INTO proactive_topics VALUES(?,?)
                                  ON CONFLICT(goal_id) DO UPDATE SET review_day = excluded.review_day""", (gid, day))
            self.store.execute("DELETE FROM proactive_exclusions WHERE topic = ?", (gid,))

    @staticmethod
    def _reminder_day(day):
        try:
            return date.fromisoformat(day.strip()).isoformat()
        except ValueError:
            raise ValueError("Enter a date in YYYY-MM-DD format.") from None

    def _derive_goal_followups(self):
        if self.pref("proactive_automatic") != "1" or self.current.persistence == "session_only":
            return
        today = clock.today()
        with self.store:
            self.store.execute(
                """INSERT OR IGNORE INTO proactive_followups
                   (id, scope, question, due_day, planned_day, topic, goal_id, origin, changed_utc)
                   SELECT 'goal:' || id || ':' || review_day, '', '', review_day, review_day,
                          id, id, 'automatic', ?
                   FROM (SELECT goals.id, COALESCE(t.review_day, goals.target_date) AS review_day
                         FROM goals JOIN proactive_topics t ON t.goal_id = goals.id
                         WHERE status = 'active') AS candidate
                   WHERE review_day BETWEEN ? AND ?
                   AND NOT EXISTS (SELECT 1 FROM proactive_exclusions x WHERE x.topic = candidate.id)
                   AND NOT EXISTS (SELECT 1 FROM proactive_followups f
                                   WHERE f.id = 'goal:' || candidate.id || ':' || candidate.review_day)
                   ORDER BY review_day, id
                   LIMIT 20""",
                (db.utc_now(), (today - timedelta(days=30)).isoformat(), (today + timedelta(days=30)).isoformat()))

    def followups(self, view, week=None):
        conn, scope = self._proactive_scope()
        if conn is self.store:
            self._derive_goal_followups()
        now = clock.now()
        first = week or now.date()
        if view == "Weekly review":
            first -= timedelta(days=first.weekday())
        rows = repo.list_view(conn, scope, view, first.isoformat(),
                              (clock.utc() - timedelta(days=30)).isoformat(),
                              (first + timedelta(days=6)).isoformat())
        visible = [self._followup_text(row) for row in rows
                   if row["origin"] == "requested" or self.pref("proactive_automatic") == "1"]
        blocked = self._proactive_blocked_goals() if any(r["origin"] == "automatic" for r in visible) else set()
        visible = [row for row in visible if row["origin"] == "requested" or row["goal_id"] not in blocked]
        if view == "Weekly review":
            by_occurrence = {}
            for row in visible:
                source = row["milestone_id"] or (row["goal_id"] if row["origin"] == "automatic" else row["id"])
                key = (source, row["planned_day"])
                previous = by_occurrence.get(key)
                if previous is None or row["outcome_utc"] > previous["outcome_utc"]:
                    by_occurrence[key] = row
            return list(by_occurrence.values())
        return visible

    def _followup_text(self, row):
        if row["question"]:
            return row
        goal = row["goal"]
        questions = {
            "gentle": f"Did you get a chance to make progress on {goal}?",
            "balanced": f"What changed with {goal}, and what got in the way?",
            "direct": f"Is the plan for {goal} still realistic?",
            "analytical": f"What progress and obstacles have you noticed with {goal}?",
        }
        return {**row, "question": questions.get(self.pref("proactive_style"), questions["gentle"])}

    def change_followup(self, shown, action, *, day="", evidence_id=""):
        conn, scope = self._proactive_scope()
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            row = repo.get(conn, scope, shown["id"])
            if (not row or any(row[key] != shown[key] for key in ("revision", "owner_revision", "status"))
                    or row["origin"] == "automatic" and self.pref("proactive_automatic") != "1"
                    or row["status"] not in ("open", "dismissed", "resolved")):
                raise ValueError("This follow-up changed. Open it again to see the latest status.")
            if row["status"] != "open" and (action != "restore" or row["state"] == "open"):
                raise ValueError("This question is closed by its current outcome.")
            if action == "later":
                conn.execute("UPDATE proactive_followups SET due_day = ? WHERE id = ?",
                             (self._reminder_day(day), row["id"]))
            elif action == "exclude":
                conn.execute("INSERT OR IGNORE INTO proactive_exclusions VALUES(?)", (row["topic"],))
            elif action == "evidence":
                if not conn.execute("SELECT 1 FROM progress WHERE id = ? AND goal_id = ? AND origin <> 'model_inference'",
                                    (evidence_id, row["goal_id"])).fetchone():
                    raise ValueError("Choose an approved progress note for this goal.")
                conn.execute("UPDATE proactive_followups SET evidence_id = ? WHERE id = ?", (evidence_id, row["id"]))
            elif action == "met" and row["milestone_id"]:
                goals_repo._set_milestone_status(conn, row["milestone_id"], "met")
            elif action in ("resolve", "dismiss", "restore"):
                state = {"resolve": "resolved", "dismiss": "dismissed", "restore": "open"}[action]
                conn.execute("UPDATE proactive_followups SET state = ? WHERE id = ?", (state, row["id"]))
            else:
                raise ValueError("This action is unavailable.")
            conn.execute("UPDATE proactive_followups SET revision = revision + 1, changed_utc = ? WHERE id = ?",
                         (db.utc_now(), row["id"]))

    def proactive_attention_available(self, sid=""):
        return not repo.attention_used(self.store, clock.today().isoformat(), sid or "")

    def followup_week_status(self, row):
        if row["status"] == "dismissed":
            return "Skipped"
        if row["status"] == "resolved":
            if row["approved_evidence"] and row["milestone_status"] != "met":
                return {"setback": "Blocked", "progress": "Partly done"}.get(row["evidence_kind"], "Unknown")
            return "Done"
        if row["due_day"] != row["planned_day"]:
            return "Changed"
        return "Unknown"

    def startup_followup(self):
        if (self.pref("proactive_startup") != "1" or self.current.mode != "formal"
                or self.current.id or self.current.persistence == "session_only"
                or experiment_rules.in_quiet_hours(clock.now(), self.pref("quiet_hours"))):
            return None
        self._derive_goal_followups()
        day = clock.today().isoformat()
        with self.store:
            self.store.execute("BEGIN IMMEDIATE")
            repo.compact(self.store, (clock.today() - timedelta(days=30)).isoformat())
            requested = repo.requested_startup(self.store, day)
            if requested:
                key = f"requested:{requested['id']}:{requested['revision']}"
                self.store.execute("INSERT INTO proactive_attention VALUES(?,?,?,?,?)",
                                   (key, requested["id"], "", day, db.utc_now()))
                return requested
            return self._claim_unsolicited()

    def _claim_unsolicited(self, sid="", goal_id=""):
        level = self.pref("proactive_level")
        if (level not in ("low", "high") or self.pref("proactive_automatic") != "1"
                or not self.proactive_attention_available(sid)):
            return None
        now = clock.utc()
        since = (now - timedelta(days=7)).isoformat()
        count = self.store.execute("""SELECT COUNT(*) FROM proactive_attention
                                      WHERE shown_utc > ? AND id NOT LIKE 'requested:%'""",
                                   (since,)).fetchone()[0]
        if count >= (1 if level == "low" else 3):
            return None
        today = clock.today()
        rows = repo.due_automatic(self.store, today.isoformat(), (today - timedelta(days=30)).isoformat(),
                                  since, 1 if level == "low" else 2, goal_id)
        if rows:
            blocked = self._proactive_blocked_goals()
        for row in rows:
            if row["goal_id"] in blocked:
                continue
            self.store.execute("INSERT INTO proactive_attention VALUES(?,?,?,?,?)",
                               (db.new_id(), row["id"], sid, today.isoformat(), db.utc_now()))
            return self._followup_text(row)
        return None

    def _proactive_blocked_goals(self):
        blocked = eligible.resolve(self.store).blocked
        if not blocked:
            return set()
        return {row["goal_id"] for row in self.store.execute("SELECT goal_id, context_id FROM goal_contexts")
                if row["context_id"] in blocked}

    def reply_followup(self, sid, turn_id):
        """Offer a local question only when the latest conversation names one eligible goal."""
        if (self.pref("proactive_automatic") != "1" or self.pref("proactive_level") not in ("low", "high")
                or sid != self.current.id or self.current.mode != "formal"
                or self.current.persistence != "saved" or sid in self.processing
                or self.practice or self.investigation or self.prepared
                or experiment_rules.in_quiet_hours(clock.now(), self.pref("quiet_hours"))):
            return None
        turns = self.turns(sid)
        if len(turns) < 2 or turns[-2]["id"] != turn_id or turns[-1]["role"] != "assistant" or "?" in turns[-1]["text"]:
            return None
        message = turns[-2]["text"]
        if (experiment_rules.wants_quiet(message) or recall.is_closing(message)
                or safety.danger_cue(message) or safety.medical_request(message)):
            return None
        # A report may already answer the due question. Limit chat offers to a
        # clear invitation to discuss the topic without a progress claim.
        if not re.fullmatch(r"(?:let's talk about|can we talk about|i want to talk about) [^.!?]+[.?]?",
                            message.strip(), re.IGNORECASE):
            return None
        if (self.store.execute("SELECT 1 FROM experiment_finishes WHERE closed_utc IS NULL AND reopened_utc IS NULL").fetchone()
                or any(o["turn_id"] == turns[-1]["id"] for o in self.experiment_cards(sid))
                or self.practice_offers_here()):
            return None
        goals = [r["id"] for r in self.store.execute(
            """SELECT g.id FROM goals g JOIN proactive_topics t ON t.goal_id = g.id
               WHERE g.status = 'active' AND length(trim(g.text)) >= 8
               AND instr(lower(?), lower(trim(g.text))) > 0 LIMIT 2""", (message,))]
        if len(goals) != 1:
            return None
        self._derive_goal_followups()
        with self.store:
            self.store.execute("BEGIN IMMEDIATE")
            return self._claim_unsolicited(sid, goals[0])

    def proactive_feedback(self, rating, row):
        if rating == "never":
            self.change_followup(row, "exclude")
            return
        if rating == "answered":
            self.change_followup(row, "resolve")
        if rating not in ("useful", "timing", "answered"):
            raise ValueError("Choose a feedback option.")
        conn, _ = self._proactive_scope()
        with conn:
            conn.execute(
                """INSERT INTO proactive_feedback VALUES(?,1)
                   ON CONFLICT(rating) DO UPDATE SET total = total + 1""", (rating,))

    def prepare_followup_dot(self, task, day, timing):
        """An explicit desktop request. Write an ordinary editable Dot card."""
        task, timing = " ".join(task.split()), " ".join(timing.split())
        when = self._reminder_day(day)
        if self.current.mode != "formal" or self.current.id in self.processing:
            raise ValueError("Open a formal conversation to prepare a message for Dot.")
        if not task or not timing or len(task) > 500 or len(timing) > 200:
            raise ValueError("Enter a task and time, or explicitly let Dot choose a time.")
        if when < clock.today().isoformat():
            raise ValueError("Choose today or a future date.")
        if (self.session() or {}).get("state") in ("ended", "reviewed"):
            raise ValueError("Continue the conversation before drafting for Dot.")
        zone = clock.zone_name() or f"UTC{clock.offset(clock.now())}"
        text = f"Please schedule {task} on {when} ({zone}). Timing: {timing}."
        sid = self._ensure_row()
        conn = self.conn_for(sid)
        # Work with the existing card and transport; the view never posts directly.
        tid = sessions_repo.add_turn(conn, sid, "journal", "Prepared a scheduling request for Dot.",
                                     self.current.settings.to_json(), "journal")
        card = router.dot_card(text, True)
        card["payload"]["followup_day"] = when
        return proposals.save_chat_proposals(conn, sid, tid, [card])[0]
