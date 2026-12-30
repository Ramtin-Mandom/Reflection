"""Controller part: who is who, which notes tell of one occasion, notes without a section, and what changed. All of it is the user's
own decision on this computer: nothing here calls an agent, and each decision can be undone."""
from app import entity_repo, personal_repo


class PeopleMixin:
    def waiting(self):
        """What only the user can settle: {"people", "occasions", "unfiled"}."""
        return {"people": entity_repo.to_review(self.store), "occasions": entity_repo.events_to_review(self.store),
                "unfiled": personal_repo.unfiled(self.store)}

    def people(self):
        """The people, organizations and projects the user told apart, with their mentions and periods."""
        return [{"person": p, "mentions": entity_repo.mentions(self.store, "m.entity_id = ?", (i,)), "periods": entity_repo.periods(self.store, i)}
                for i, p in entity_repo.people(self.store).items() if p.type != "self"]

    def same_person(self, mention_ids, entity_id=None, name=None):
        """These mentions are `entity_id`, or a person not known yet. Returns the operation, for Undo."""
        return entity_repo.assign(self.store, mention_ids, entity_id, name)[0]

    def split_person(self, entity_id, mention_ids, name=None):
        return entity_repo.split(self.store, entity_id, mention_ids, name)[0]

    def merge_people(self, keep, other):
        return entity_repo.merge(self.store, keep, other)

    def rename_person(self, entity_id, name):
        return entity_repo.rename(self.store, entity_id, name)

    def unsure_about(self, mention_ids):
        """"I may have mixed them up": they belong to nobody until the user decides again."""
        return entity_repo.release(self.store, mention_ids, "disputed")

    def same_occasion(self, observation_id, same):
        return entity_repo.settle_event(self.store, observation_id, same)

    def undo_decision(self, op):
        return entity_repo.undo(self.store, op)

    def file_note(self, observation_id, context_ids):
        """Files a note that had no section."""
        o = personal_repo.observation(self.store, observation_id)
        personal_repo.correct_observation(self.store, observation_id, context_ids=context_ids, expected_version=o["version"] if o else None)

    # ------------------------------------------------------------------ what changed
    def what_changed(self, observation_id):
        """The story of one note, newest first: [{"kind", "before", "after", "event_date", "recorded", "actor", "session"}]. `kind`:
        "correction" (it was wrong), "change" (it was true and changed later), "status" or "told"."""
        o = personal_repo.observation(self.store, observation_id)
        if o is None:
            return []
        rows, now = [], {k: o[k] for k in ("text", "event_date", "status")}
        for r in reversed(personal_repo.revisions(self.store, observation_id)):
            before = {**now, **{k: v for k, v in r["old"].items() if k in now}}
            rows.append({"kind": "status" if set(r["old"]) <= {"status"} else r["reason"], "before": before, "after": now,
                         "event_date": now["event_date"], "recorded": r["created_utc"], "actor": r["actor"], "commit": r["commit_id"]})
            now = before
        rows.append({"kind": "told", "before": None, "after": now, "event_date": now["event_date"], "recorded": o["recorded_utc"],
                     "actor": "user", "commit": o["commit_id"]})
        later = personal_repo.observation(self.store, o["superseded_by"]) if o["superseded_by"] else None
        if later:
            rows.insert(0, {"kind": "change", "before": {k: o[k] for k in ("text", "event_date", "status")},
                            "after": {k: later[k] for k in ("text", "event_date", "status")}, "event_date": later["event_date"],
                            "recorded": later["recorded_utc"], "actor": "user", "commit": later["commit_id"]})
        return rows

    def note_story(self, observation_id):
        """What else is known about a note: who is in it, the occasion's other notes and what the user said about how long something held."""
        event = entity_repo.event_of(self.store, observation_id)
        others = [personal_repo.observation(self.store, i) for i in entity_repo.event_notes(self.store, event) if i != observation_id] if event else []
        found = [r[0] for r in self.store.execute("SELECT period_id FROM period_sources WHERE observation_id = ?", (observation_id,))]
        return {"people": [m for m in entity_repo.mentions(self.store, "m.observation_id = ?", (observation_id,)) if m["name"] != entity_repo.SELF],
                "occasion": others, "periods": [p for p in entity_repo.periods(self.store) if p["id"] in found]}

    def notes_of_person(self, entity_id):
        """The IDs of the notes that speak of this person, for the history filter."""
        return {m["observation_id"] for m in entity_repo.mentions(self.store, "m.entity_id = ? AND m.status = 'confirmed'", (entity_id,))}
