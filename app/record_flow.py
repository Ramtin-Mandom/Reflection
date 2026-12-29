"""Controller part: a section's history and overview (`app/personal_repo.py`) and the Mental State timeline
(`app/mental_repo.py`). Everything here is local: it works with no provider and no network, and saving an entry gives
no provider access to it."""
import json

from app import db, mental_repo, personal_repo, safety


class RecordMixin:
    # ------------------------------------------------------------------ sections
    def section_history(self, context_id):
        context = self.context(context_id)
        return personal_repo.history(self.store, context) if context else []

    def section_overview(self, context_id):
        context = self.context(context_id)
        return personal_repo.overview(self.store, context) if context else None

    def set_section_overview(self, context_id, text):
        personal_repo.set_overview(self.store, self.context(context_id), text)

    def observation(self, observation_id):
        return personal_repo.observation(self.store, observation_id)

    def add_observation(self, context_ids, text, event_date=""):
        return personal_repo.add_observation(self.store, context_ids, text, event_date)

    def correct_observation(self, observation_id, text=None, event_date=None, context_ids=None,
                            expected_version=None):
        return personal_repo.correct_observation(self.store, observation_id, text, event_date, context_ids,
                                                 expected_version)

    def add_observation_change(self, observation_id, text, event_date=""):
        return personal_repo.add_change(self.store, observation_id, text, event_date)

    def set_observation_status(self, observation_id, status):
        personal_repo.set_observation_status(self.store, observation_id, status)

    def delete_observation(self, observation_id):
        personal_repo.delete_observation(self.store, observation_id)

    def section_items(self, context_id):
        """Longer-lived notes that group entries about the same thing, with "count" and the titles of "related" ones."""
        out = []
        for item in personal_repo.list_items(self.store, context_id):
            others = [r["to_item"] if r["from_item"] == item["id"] else r["from_item"]
                      for r in personal_repo.relations(self.store, item["id"])]
            titles = [r["title"] for i in others for r in self.store.execute(
                "SELECT title FROM personal_items WHERE id = ? AND status != 'archived'", (i,))]
            count = self.store.execute("SELECT COUNT(*) FROM personal_observations WHERE item_id = ?",
                                       (item["id"],)).fetchone()[0]
            out.append({**item, "count": count, "related": titles})
        return out

    def update_item(self, item_id, expected_version=None, **changes):
        personal_repo.update_item(self.store, item_id, "status" if set(changes) == {"status"} else "correction",
                                  expected_version, **changes)

    def delete_item(self, item_id):
        """The entries it groups stay in the history."""
        personal_repo.delete_item(self.store, item_id)

    def record_revisions(self, record_id):
        return personal_repo.revisions(self.store, record_id)

    # ------------------------------------------------------------------ Mental State
    def add_check_in(self, **fields):
        """Saves a check-in the user wrote. Returns {"id", "danger"}: danger tells the UI to show Help at once."""
        eid = mental_repo.add(self.store, **fields)
        return {"id": eid, "danger": self.check_in_danger(fields)}

    def update_check_in(self, entry_id, expected_version=None, **fields):
        mental_repo.update(self.store, entry_id, expected_version, **fields)
        return {"id": entry_id, "danger": self.check_in_danger(fields)}

    @staticmethod
    def check_in_danger(fields):
        if fields.get("safety_text") and fields.get("safety_when") in ("now", "unclear", "") \
                and fields.get("safety_about") != "someone_else":
            return True
        texts = [fields.get("words"), fields.get("support"), fields.get("safety_text")]
        return any(safety.danger_cue(t) for t in texts + [t for _, t in fields.get("links") or ()] if t)

    def confirm_check_in(self, entry_id):
        mental_repo.confirm(self.store, entry_id)

    def delete_check_in(self, entry_id):
        mental_repo.delete(self.store, entry_id)

    def check_in(self, entry_id):
        return mental_repo.get(self.store, entry_id)

    def mental_timeline(self, start, end):
        return mental_repo.timeline(self.store, start, end)

    def undated_check_ins(self):
        """Feelings from conversations that didn't say when. They are on no day of the timeline."""
        return mental_repo.undated(self.store)

    def export_mental_state(self, path):
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(mental_repo.export_json(self.store, db.utc_now()))

    # ------------------------------------------------------------------ the user's own support notes
    def support_plan(self):
        """{"steps", "contacts"}: what the user wrote for hard moments. Shown with Help, never sent anywhere."""
        try:
            data = json.loads(self.pref("support_plan") or "{}")
        except ValueError:
            data = {}
        return {k: str(data.get(k) or "") for k in ("steps", "contacts")}

    def set_support_plan(self, steps, contacts):
        self.set_pref("support_plan", json.dumps({"steps": steps.strip()[:2000], "contacts": contacts.strip()[:1000]}))
