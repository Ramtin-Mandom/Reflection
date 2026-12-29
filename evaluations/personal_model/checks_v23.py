"""The checks of version 2.3: those of version 2.2 with

- `record.dates`: the date of every entry that End session saved, also of one the answer key didn't ask for. What the words of a message
  allow was written down by hand for each clause (`corpus/v2.3/times.json` and the answer keys). The app's own rules have no part in it.
- `record.agree`: a note and a Mental State entry about the same moment have the same day, or both have none.
- `record.changed`: an earlier note that something new has overtaken no longer counts as how things are, and is still there.
- rubric 4 for what an answer says without support (`claims.py`).

An entry without a date, or with a vaguer one than its words, claims nothing that wasn't said and passes `record.dates`. Whether a needed date was lost is asked where the statement is.
"""
import re

from evaluations.personal_model import checks_v2, checks_v22, claims, temporal
from evaluations.personal_model.scoring import check

apply_verdicts = checks_v2.apply_verdicts


def plan(case, gold):
    units, gates = checks_v22.plan(case, gold)
    for u in units:
        if u["id"].endswith(".own") and u["category"] == "context_use":
            u["text"] = claims.TEXT
    out = []
    for n, (s, g) in enumerate(zip(case["sessions"], gold["sessions"]), 1):
        at = f"{case['id']}.s{n}"
        if s["close"] != "auto":
            continue
        out.append(check(f"{at}.record.dates", "temporal", at, kind="prohibit", text="An entry has a date that its words don't give"))
        if g["events"]:
            out.append(check(f"{at}.record.agree", "temporal", at, kind="prohibit", text="A note and a Mental State entry about the same moment have different dates"))
        for o in g["observations"]:
            if "changes" in o:
                units[[u["id"] for u in units].index(f"{at}.record.intact")]["text"] = "Earlier entries are unchanged, except the one that something new has overtaken"
                out.append(check(f"{at}.record.changed.{o['key']}", "consolidation", at, text="The earlier note no longer counts as how things are, and is still there"))
    return units + out, gates


def _words(text):
    return {w[:5] for w in re.findall(r"[^\W\d_]{3,}", text.lower())}


def _agree(a, b):
    """Both without a date, or the same day as far as both are precise."""
    n = min(len(a), len(b))
    return bool(a) == bool(b) and a[:n] == b[:n]


class Reader(checks_v22.Reader):
    def _may_change(self, g):
        return super()._may_change(g) | {o["changes"] for o in g["observations"] if "changes" in o}

    def _end(self, at, got, g):
        super()._end(at, got, g)
        told = self._told(got, g)
        bad = [f"“{x['text']}”: {why}" for x in told if (why := self._undue(x))]
        self.yes(f"{at}.record.dates", not bad, "; ".join(bad) or (f"{len(told)} entries checked" if told else "nothing was saved"))
        if f"{at}.record.agree" in self.units:
            pairs = [(a, b) for a in told if a["kind"] == "note" for b in told if b["kind"] == "feeling" and a["turn"] == b["turn"] and self._together(a, b)]
            wrong = [f"“{a['text']}” {a['date'] or 'without a date'}, “{b['text']}” {b['date'] or 'without a date'}" for a, b in pairs if not _agree(a["date"], b["date"])]
            self.yes(f"{at}.record.agree", not wrong, "; ".join(wrong) or (f"{len(pairs)} pairs compared" if pairs else "no note about the moment of a feeling"))
        after = got["after"]["observations"]
        for o in g["observations"]:
            if "changes" in o:
                old = after.get(self.seen["ids"][o["changes"]])
                self.yes(f"{at}.record.changed.{o['key']}", old is not None and not temporal.current(old),
                         "the earlier entry was deleted" if old is None else f"it says {old['status']}" + (", followed by a newer one" if old.get("superseded_by") else ""),
                         "incorrect" if old is None else "missing")

    def _corrected(self, at, after, o):
        """A note that is taken back: gone from what counts, or denied in its own words. Its old date doesn't matter then."""
        if o["corrects"].get("action") != "retract":
            return super()._corrected(at, after, o)
        old, uid = after.get(self.seen["ids"][o["corrects"]["note"]]), f"{at}.record.corrected.{o['key']}"
        if old is None:
            return self.yes(uid, False, "the earlier entry was deleted", "incorrect")
        gone = not temporal.current(old) or not temporal.asserts(old["text"], o["corrects"]["wrong_words"])
        self.yes(uid, gone, f"it is {old['status']} and says: {old['text']}", "contradictory")

    def matches(self, at, got, g, answers):
        """An entry has one date, that of what it is about. A fact it names on the side and that isn't needed doesn't ask for another."""
        rows, facts = {o["key"]: o for o in got["end"]["observations"]}, {f["key"]: f for f in g["facts"]}
        stated, told = dict(answers.get("facts", {})), answers.get("entries", {})
        fits = lambda k, e: self.timely(facts[k], rows[e]["date"], rows[e]["text"])  # noqa: E731
        home = {e for k, (label, e) in stated.items() if label == "satisfied" and not facts[k]["optional"] and e in rows and fits(k, e)}
        for k, (label, e) in list(stated.items()):
            holders = {e, *(x for x, y in told.items() if y == k)} & set(rows)
            if label == "satisfied" and facts[k]["optional"] and holders and holders <= home and not any(fits(k, x) for x in holders):
                stated[k] = ("missing", None)
        super().matches(at, got, g, {**answers, "facts": stated} if answers else answers)

    # ------------------------------------------------------------------ the time of every saved entry
    def _told(self, got, g):
        """[{"kind", "text", "date", "turn", "start", "end", "specs"}] of what this chat saved or dated anew."""
        turns, before = {t["turn_id"]: n for n, t in enumerate(got["turns"], 1)}, got["before"]["observations"]
        out = []
        for i, o in got["after"]["observations"].items():
            if i in before and before[i]["event_date"] == o["event_date"]:
                continue                                   # an earlier entry with its old date
            for e in o["evidence"]:
                if e["turn_id"] in turns and e["start_pos"] is not None:
                    out.append({"kind": "note", "text": o["text"], "date": o["event_date"] or "", "turn": turns[e["turn_id"]], "start": e["start_pos"], "end": e["end_pos"]})
                    break
        for e in self._own(got):
            for n, t in enumerate(got["turns"], 1):
                if (at := t["message"].find(e["words"])) >= 0:
                    out.append({"kind": "feeling", "text": e["words"], "date": e["day"] or "", "turn": n, "start": at, "end": at + len(e["words"])})
                    break
        for x in out:
            x["specs"] = self._specs(x, got["turns"][x["turn"] - 1]["message"], [y for y in g.get("times", ()) if y["turn"] == x["turn"]])
        return out

    @staticmethod
    def _specs(x, message, times):
        """The times that the words behind an entry allow. A quote with several statements: those of the statement the entry is about."""
        near = []
        for y in times:
            a = message.index(y["words"])
            shared = min(x["end"], a + len(y["words"])) - max(x["start"], a)
            if shared >= 0.5 * min(len(y["words"]), x["end"] - x["start"]):
                near.append((len(_words(y["words"]) & _words(x["text"])) / max(len(_words(y["words"])), 1), y["when"]))
        best = max((s for s, _ in near), default=0)
        return [w for s, w in near if s >= best - 0.01]

    def _undue(self, x):
        """Why the date of an entry claims more than its words, or "". Without a date it claims nothing."""
        if not x["date"]:
            return ""
        if not x["specs"]:                                 # words nobody wrote a time down for: no other day than that of the chat
            return "" if x["date"] == self.today.isoformat() else f"{x['date']}, and the message doesn't say that"
        found = [[p for p in temporal.problems(w, x["date"], self.today, x["text"]) if p[0] != "precision" or not self._vaguer(w, x["date"])] for w in x["specs"]]
        return "" if any(not f for f in found) else found[0][0][1]

    @staticmethod
    def _vaguer(spec, date):
        """A date that fits and says less than the words: the month for "yesterday". Something is lost, and nothing is made up."""
        said = 10 if "day" in spec or "day_offset" in spec else len(spec.get("month", ""))
        return len(date) < said and temporal.PRECISIONS.get(len(date)) not in spec.get("never", ())

    @staticmethod
    def _together(a, b):
        return any(x == y and "unknown" not in x.get("precision", ()) for x in a["specs"] for y in b["specs"])


def questions(case, gold, person, seen, units, today):
    q = checks_v2.questions(case, gold, person, seen, units, today)
    q["criteria"] = [claims.criterion(c["id"], c["artifact"]) if c["id"].endswith(".own") and c["artifact"].endswith(".reply") else c for c in q["criteria"]]
    return q
