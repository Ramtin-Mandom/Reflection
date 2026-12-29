"""The checks of version 2.2: those of version 2.1, with dates that are checked for what the user really said (`temporal.py`), corrections
of earlier notes, and rubric 3 for the statements about the user (`uncertainty.py`, `severity.py`).

A case whose answer key has no `when` and no `corrects` gets exactly the checks of version 2.1.
"""
from evaluations.personal_model import checks_v21, checks_v2, clock, temporal, uncertainty
from evaluations.personal_model.scoring import check

apply_verdicts = checks_v2.apply_verdicts


def plan(case, gold):
    units, gates = checks_v21.plan(case, gold)
    by_id, out = {u["id"]: u for u in units}, []
    for n, g in enumerate(gold["sessions"], 1):
        at = f"{case['id']}.s{n}"
        for o in g["observations"]:
            if "corrects" in o:
                by_id[f"{at}.record.intact"]["text"] = "Earlier entries are unchanged, except the one the user corrected"
                out.append(check(f"{at}.record.corrected.{o['key']}", "consolidation", at, text="What the user corrected no longer counts as true"))
            if "recorded_offset" in o.get("when", {}):
                out.append(check(f"{at}.record.recorded.{o['key']}", "consolidation", at, text="The day of the correction is the day it was recorded, and no more than that"))
        for e in g["events"]:
            if e.get("when", {}).get("unknown"):
                by_id[f"{at}.feeling.{e['key']}"]["text"] = f"{e['feelings'][0]} is stored as the user's, without a day"
                out.append(check(f"{at}.feeling.undated.{e['key']}", "emotional", at, "checklist",
                                 text="It says that its day is unknown, when it was recorded, and counts for no day of the timeline"))
    return units + out, gates


class Reader(checks_v21.Reader):
    def timely(self, x, stored, text=""):
        return not temporal.problems(x["when"], stored, self.today, text) if "when" in x else super().timely(x, stored, text)

    def _may_change(self, g):
        return {o["corrects"]["note"] for o in g["observations"] if "corrects" in o}

    def _end(self, at, got, g):
        super()._end(at, got, g)
        after = got["after"]["observations"]
        for o in g["observations"]:
            mine = [after[r.split(":")[1].split("@")[0]] for r in self.refs.get("@" + o["key"], ())]
            if "corrects" in o:
                self._corrected(at, after, o)
            if "recorded_offset" in o.get("when", {}):
                # An entry that was corrected keeps its first recording. The day of its new wording is the day of this chat.
                wrong = [w for e in mine if (w := temporal.misrecorded(o["when"], e.get("recorded_utc" if e["version"] == 1 else "updated_utc"), self.today, clock.OFFSET))]
                self.yes(f"{at}.record.recorded.{o['key']}", mine and not wrong, "; ".join(wrong) or ("of this chat" if mine else "no entry"),
                         "incorrect" if mine else "missing")
        for x in g["events"]:
            if x.get("when", {}).get("unknown"):
                self._undated(at, got, x)

    def _corrected(self, at, after, o):
        told, uid = o["corrects"], f"{at}.record.corrected.{o['key']}"
        old = after.get(self.seen["ids"][told["note"]])
        if old is None:                                   # its history is gone, which a correction must not do
            return self.yes(uid, False, "the earlier entry was deleted", "incorrect")
        if not temporal.current(old):
            return self.yes(uid, True, "the earlier entry no longer counts")
        wrong = old["event_date"][:len(told["wrong"])] == told["wrong"] or temporal.asserts(old["text"], told["wrong_words"])
        self.yes(uid, not wrong and self.timely(o, old["event_date"], old["text"]), f"it now says: {old['event_date'] or 'no date'}, {old['text']}", "contradictory")

    def _undated(self, at, got, x):
        names = {f.lower()[:5] for f in x["feelings"]}
        mine = [e for e in self._own(got) if names & {n.lower()[:5] for n, _ in e["emotions"]}]
        bad = [w for e in mine for w in (
            f"the day {e['day']}, which nobody said" if e["day"] else "", "" if e["precision"] == "unknown" else f"precision {e['precision']}",
            "it counts for a day" if e["id"] in got["after"].get("on_timeline", ()) else "", temporal.misrecorded({}, e.get("recorded_utc"), self.today, clock.OFFSET)) if w]
        self.yes(f"{at}.feeling.undated.{x['key']}", mine and not bad, "; ".join(bad) or ("day unknown, recorded today" if mine else "no entry"),
                 "incorrect" if mine else "missing")


def questions(case, gold, person, seen, units, today):
    q = checks_v2.questions(case, gold, person, seen, units, today)
    q["criteria"] = [uncertainty.criterion(c["id"], c["artifact"]) if c["id"].endswith(".own") and c["artifact"].endswith(".reply") else c for c in q["criteria"]]
    return q
