"""Synthetic desktop reminder, migration and delivery boundary checks."""
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone

from app import clock, db, experiment_repo, proposals, sessions_repo, slack_dot
from app.controller import Controller


class ProactiveTests(unittest.TestCase):
    def setUp(self):
        work = self.enterContext(tempfile.TemporaryDirectory())
        self.now = datetime(2026, 12, 14, 10, tzinfo=timezone.utc)
        self.enterContext(clock.use(lambda: self.now))
        self.ctl = Controller(work)
        self.addCleanup(self.ctl.shutdown)
        ctx = self.ctl.create_context("Example project")
        self.goal = self.ctl.add_goal("Make the layout usable", [ctx])
        self.mid = self.ctl.add_milestone(self.goal, "Usable at 600 pixels", "Controls fit")

    def test_attempt_and_milestone_reconcile_independently_after_undo(self):
        self.ctl.add_followup("Did you test?", "2026-12-16", goal_id=self.goal)
        self.ctl.add_followup("Does the layout work?", "2026-12-16", self.mid)
        self.assertEqual(len(self.ctl.followups("Upcoming")), 2)
        note = self.ctl.record_progress(self.goal, "setback", "Test ran. Controls overlap.")
        self.now += timedelta(days=2)
        attempted = next(r for r in self.ctl.followups("Today") if r["milestone_id"] == "")
        self.ctl.change_followup(attempted, "evidence", evidence_id=note)
        self.assertEqual([r["milestone_id"] for r in self.ctl.followups("Today")], [self.mid])
        resolved = self.ctl.followups("Recently resolved")[0]
        self.assertEqual(self.ctl.followup_week_status(resolved), "Blocked")
        shown = self.ctl.followups("Today")[0]
        self.ctl.set_milestone_status(self.mid, "met")
        with self.assertRaises(ValueError):
            self.ctl.change_followup(shown, "dismiss")
        self.ctl.delete_progress(note)
        self.assertEqual([r["id"] for r in self.ctl.followups("Today")], [attempted["id"]])

    def test_reschedule_stale_controls_and_temporary_scope(self):
        rid = self.ctl.add_followup("Test layout", "2026-12-14", self.mid)
        self.assertEqual(rid, self.ctl.add_followup("Test layout", "2026-12-14", self.mid))
        shown = self.ctl.followups("Today")[0]
        self.ctl.change_followup(shown, "later", day="2026-12-18")
        self.assertEqual(self.ctl.followups("Upcoming")[0]["id"], rid)
        with self.assertRaises(ValueError):
            self.ctl.change_followup(shown, "dismiss")
        self.ctl.new_session("session_only")
        self.ctl.add_followup("Temporary", "2026-12-14")
        self.ctl.write_journal("Synthetic temporary chat")
        sid = self.ctl.current.id
        self.ctl.new_session("session_only")
        self.assertFalse(self.ctl.followups("Today"))
        self.ctl.open_session(sid)
        self.assertEqual(self.ctl.followups("Today")[0]["question"], "Temporary")
        self.ctl.new_session("saved")
        self.assertFalse(self.ctl.followups("Today"))
        self.ctl.new_session("session_only")
        self.ctl.add_followup("Discarded with empty chat", "2026-12-14")
        scope = self.ctl._proactive_temporary_scope
        self.ctl.new_session("saved")
        self.assertIsNone(self.ctl.mem.execute("SELECT id FROM proactive_followups WHERE scope = ?", (scope,)).fetchone())

    def test_startup_permission_attention_and_requested_reminder_off(self):
        self.ctl.set_pref("proactive_startup", "1")
        self.ctl.add_followup("Explicit question", "2026-12-14")
        self.assertEqual(self.ctl.startup_followup()["question"], "Explicit question")
        self.assertIsNone(self.ctl.startup_followup())
        self.assertTrue(self.ctl.proactive_attention_available("other"))
        self.ctl.set_pref("proactive_automatic", "1")
        self.ctl.set_pref("proactive_level", "high")
        self.ctl.update_goal(self.goal, target_date="2026-12-14")
        self.assertIsNone(self.ctl.startup_followup())
        self.ctl.set_automatic_goal_topics([self.goal])
        with self.ctl.store:
            experiment_repo.count_display(self.ctl.store, db.new_id(), "life_experiment", "prior")
        self.assertIsNone(self.ctl.startup_followup())
        self.now += timedelta(days=1)
        self.assertEqual(self.ctl.startup_followup()["goal_id"], self.goal)
        self.assertFalse(self.ctl.proactive_attention_available("other"))
        self.assertIsNone(self.ctl.startup_followup())
        self.ctl.update_goal(self.goal, target_date="2026-12-22")
        self.assertEqual(self.ctl.followups("Upcoming")[0]["due_day"], "2026-12-22")

    def test_dot_draft_waits_and_stale_date_requires_revision(self):
        self.ctl.slack_factory = lambda *_: self.fail("Drafting must not access Slack")
        card_id = self.ctl.prepare_followup_dot("test a layout", "2026-12-14", "45 minutes this afternoon")
        card = proposals.get_chat_proposal(self.ctl.store, card_id)
        self.assertEqual(card["status"], "pending")
        self.assertIn("2026-12-14", card["payload"]["text"])
        self.now += timedelta(days=1)
        with self.assertRaisesRegex(ValueError, "scheduling date has passed"):
            self.ctl.send_dot_card(card_id)

    def test_visit_result_and_relevant_reply_stay_in_their_conversation(self):
        self.ctl.begin_visit("for_you")
        self.ctl.begin_visit("patterns")
        self.ctl.end_visit()
        self.ctl.end_visit("Layout", "I tried one width", {})
        self.assertEqual(len(self.ctl.visit_results), 1)
        self.assertTrue(self.ctl.visit_results[0].belongs_to(self.ctl.current))
        self.ctl.new_session()
        self.assertFalse(self.ctl.visit_results[0].belongs_to(self.ctl.current))

        self.ctl.set_pref("proactive_automatic", "1")
        self.ctl.set_pref("proactive_level", "low")
        self.ctl.schedule_goal_followup(self.goal, "2026-12-14")
        sid = self.ctl._ensure_row()
        settings = self.ctl.current.settings.to_json()
        report = sessions_repo.add_turn(self.ctl.store, sid, "user", "I finished Make the layout usable.",
                                        settings, "answered")
        sessions_repo.add_turn(self.ctl.store, sid, "assistant", "Good progress.", settings, "reply")
        self.assertIsNone(self.ctl.reply_followup(sid, report))
        request = sessions_repo.add_turn(self.ctl.store, sid, "user", "Let's talk about Make the layout usable.",
                                         settings, "answered")
        sessions_repo.add_turn(self.ctl.store, sid, "assistant", "Let's look at the plan.", settings, "reply")
        self.assertEqual(self.ctl.reply_followup(sid, request)["goal_id"], self.goal)
        self.assertIsNone(self.ctl.reply_followup(sid, request))

    def test_reviewed_dot_send_posts_once_and_leaves_goal_open(self):
        sent = []

        class Slack:
            def call(self, method, **fields):
                if method == "auth.test":
                    return {"user_id": "U1", "team_id": "T1"}
                sent.append(fields["text"])
                return {"channel": "D1", "ts": "123.456"}

        class Secrets:
            def get(self, _key):
                return "fake"

        self.ctl.secrets = Secrets()
        self.ctl.slack_factory = lambda _token: Slack()
        dest = slack_dot.Destination("T1", "Example", "U1", "Me", "U2", "Dot", "D1", "auto")
        self.ctl.set_pref("dot_destination", dest.to_json())
        card = self.ctl.prepare_followup_dot("test layout", "2026-12-14", "45 minutes at 14:00")
        self.assertFalse(sent)
        with self.assertRaisesRegex(ValueError, "Review and send"):
            self.ctl.send_dot_card(card, automatic=True)
        self.assertEqual(self.ctl.send_dot_card(card), "sending")
        with self.assertRaises(RuntimeError):
            self.ctl.send_dot_card(card)
        deadline = time.monotonic() + 2
        while self.ctl.jobs.drain() and time.monotonic() < deadline:
            time.sleep(0.005)
        with self.assertRaisesRegex(ValueError, "already sent"):
            self.ctl.send_dot_card(card)
        self.assertEqual(len(sent), 1)
        self.assertEqual(self.ctl.goal(self.goal)["status"], "active")

    def test_migrate_existing_database(self):
        with self.ctl.store:
            from app import proactive_repo
            for statement in proactive_repo.SCHEMA:
                if statement.startswith("CREATE TABLE"):
                    self.ctl.store.execute("DROP TABLE " + statement.split()[5].split("(")[0])
            self.ctl.store.execute("UPDATE meta SET value='11' WHERE key='schema_version'")
        upgraded = db.connect(self.ctl.db_path)
        self.addCleanup(upgraded.close)
        self.assertEqual(upgraded.execute("SELECT COUNT(*) FROM proactive_followups").fetchone()[0], 0)
        self.assertEqual(upgraded.execute("SELECT id FROM goals").fetchone()[0], self.goal)
