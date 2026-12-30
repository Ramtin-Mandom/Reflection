"""Runs the script of one case on the real controller and writes down what happened.

Built on the driver of the Context remake benchmark (`evaluations/context_remake/driver.py`): the same disposable store, clock, provider wire and
the gate that refuses whatever the script hasn't just approved. Added here are the operations of Pattern Detective: a review after End session,
an investigation, one approved text in a chat, and the user's own decisions. The answer key never comes here.

Everything returned is plain data with the note keys of the fixture instead of IDs.
"""
import json
import os
import re
import time
from datetime import timedelta

from app import clock, entity_repo, personal_repo
from app import pattern_extract as px
from app import pattern_repo as repo
from app import pattern_rules as rules
from app.domain import Feeling
from evaluations.context_remake import driver as base
from evaluations.context_remake.driver import _plain
from evaluations.pattern_detective import corpus
from evaluations.personal_model import harness
from evaluations.personal_model.harness import Blocked

PATTERN = tuple(px.PURPOSES)
PURPOSES = (*((schema, purpose) for purpose, schema in px.SCHEMAS.items()), *base.PURPOSES)
CASE_SECONDS = 900


class Tap(base.Tap):
    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.purposes = PURPOSES


class Case(base.Case):
    def __init__(self, folder, wire, setup, case, stop=None, deadline=CASE_SECONDS):
        super().__init__(folder, wire, setup, "people", False, case["person"], False, stop, deadline)
        self.case, self.pats, self.withdrawn, self.texts = case, {}, set(), {n["key"]: n["text"] for n in corpus.history(case)}

    def open(self):
        ctl = super().open()
        for name in ("pattern_review", "pattern_chat", "pattern_investigate"):
            ctl.set_pref(name, "1")
        return ctl

    # ------------------------------------------------------------------ the record
    def add_note(self, n):
        ctl, places = self.ctl, [self.ids[k] for k in n["in"]]
        if n["key"] in self.case["generated"]:                  # a summary somebody's agent wrote, not the user's own word
            with ctl.store:
                oid = personal_repo.insert_observation(ctl.store, places, n["text"], n["date"], "model_inference")
        else:
            oid = ctl.add_observation(places, n["text"], n["date"])
        with ctl.store:
            ctl.store.execute("UPDATE personal_observations SET recorded_utc = ?, updated_utc = ? WHERE id = ?", (n["recorded"] + "T10:00:00+00:00",) * 2 + (oid,))
        self.ids[n["key"]], self.filed[n["key"]] = oid, n["in"]
        self.notes.append(n)

    def fill(self):
        super().fill()
        for group in self.case["same"]:
            with self.ctl.store:
                for k in group[1:]:
                    entity_repo.join_event(self.ctl.store, self.ids[k], self.ids[group[0]])

    def _guard(self, picked=(), share=True):
        super()._guard(picked, share)
        self.wire.secrets.update({k: self.texts[k] for k in self.withdrawn})

    def key_of(self, oid):
        """The fixture's name for a note; one the app wrote is named after its place among the new ones."""
        known = {v: k for k, v in self.ids.items()}
        if oid not in known:
            name = f"new{sum(k.startswith('new') for k in self.ids) + 1}"
            self.ids[name], known[oid] = oid, name
        return known[oid]

    def spec(self, spec):
        """A finding as plain data."""
        if spec is None:
            return None
        places = {v: k for k, v in self.ids.items()}
        effect = lambda i: {**{k: i[k] for k in ("dimension", "horizon", "direction", "magnitude", "outcome", "attribution")}, "sources": [self.key_of(s) for s in i["sources"]]}  # noqa: E731
        return {**{k: spec[k] for k in ("title", "kind", "claim", "unit", "rule", "aim")}, "contexts": [places.get(c["id"], c["id"]) for c in spec["contexts"]],
                "cases": [{"notes": [self.key_of(e["id"]) for e in c["evidence"]], "date": c["date"], "occurred": c["occurred"], "status": c["status"], "impacts": [effect(i) for i in c["impacts"]]} for c in spec["cases"]],
                "components": [{"kind": c["kind"], "text": c["text"], "sources": [self.key_of(s) for s in c.get("sources", ())]} for c in spec["components"]]}

    def snapshot(self):
        """These histories don't begin in 2026, and the app shows a timeline of at most a year."""
        ctl, whole = self.ctl, self.ctl.mental_timeline
        ctl.mental_timeline = lambda start, end: whole((clock.today() - timedelta(days=360)).isoformat(), end)
        try:
            return super().snapshot()
        finally:
            del ctl.mental_timeline

    def state(self):
        out, found = super().state(), {}
        names = {v: k for k, v in self.pats.items()}
        for p in self.ctl.patterns():
            card = repo.card(self.ctl.store, p["id"]) or next((dict(r) for r in self.ctl.store.execute("SELECT * FROM pattern_cards WHERE pattern_id = ? AND status = 'active'", (p["id"],))), None)
            found[names.get(p["id"], p["id"])] = {
                **{k: p[k] for k in ("lifecycle", "verdict", "importance", "wants", "use_chat", "standing", "queues")}, "counts": {k: p["counts"][k] for k in ("opportunities", "occurred", "not_occurred", "unknown", "unresolved")},
                "trend": rules.trend(p["spec"])["behavior"], "suggest": rules.suggestion(p["spec"], p), "card": card["text"] if card else "", "spec": self.spec(p["spec"])}
        out["patterns"] = _plain(found)
        out["refused"] = self.ctl.refused_patterns()
        return out

    # ------------------------------------------------------------------ the review after End session
    def _requests(self, batches):
        return [{"purpose": b.purpose, "notes": [self.key_of(i) for i in b.labels.versions()], "chars": len(b.text)} for b in batches]

    def _send(self, purposes, action, first):
        self._guard()
        self._during(purposes, action)
        for c in {c["prompt"]: c for c in self.wire.calls[first:]}.values():        # the last try of every request, so that one lost page isn't read as a miss
            self._transport([c], PATTERN)

    def review(self, s):
        """A quiet session is ended without a summary, so that only the pattern review calls an agent."""
        ctl, choose = self.ctl, {"new": "leave", "update": "leave", "state": "leave", "relation": "leave", **s.get("choose", {})}
        ctl.new_session()
        ctl.set_settings(feeling=Feeling.READY)
        ctl.write_journal("A quiet day.")
        ctl.end_session()
        sid = ctl.current.id
        ctl.close_without_summary(sid)
        commit = ctl.pattern_review_open(sid)
        if commit is None:
            raise Blocked("harness", "the app offered no pattern review")
        run = ctl.prepare_pattern_review(commit)
        if run.coverage["blocked_reason"]:
            raise Blocked("harness", run.coverage["blocked_reason"])
        requests, failed = [], []
        while run.state in ("review", "challenge", "incomplete"):
            if run.state == "incomplete" or run.state == "challenge" and not s.get("challenge", True):
                failed += [f"{b.purpose}: {b.error}" for b in run.waiting if run.state == "incomplete"]
                ctl.finish_pattern_review_early()               # an answer that can't be used is the app's result, not a reason to ask again
                continue
            first, waiting = len(self.wire.calls), run.waiting
            requests += self._requests(waiting)
            self._send({b.purpose for b in waiting}, ctl.approve_pattern_review, first)
        raw = [self.spec(x) for b in run.batches if b.purpose == "discovery" and b.state == "done" for x in b.result]
        changes = [{"kind": c.kind, "pattern": next((k for k, v in self.pats.items() if v == c.pattern), c.pattern), "title": c.title, "value": c.value, "why": c.why, "notes": c.notes if c.kind != "relation" else [],
                    "choice": choose[c.kind], "finding": self.spec(c.spec) if c.kind in ("new", "update") else None} for c in run.changes]
        if run.state == "differences":
            for c in run.changes:
                ctl.choose_change(c.id, choose[c.kind])
            ctl.publish_pattern_review(leave_rest=True)
        return {"requests": requests, "raw": raw, "changes": changes, "failed": failed, "coverage": _plain(run.coverage), "skipped": list(run.skipped)}

    # ------------------------------------------------------------------ an investigation
    def _ask(self, out, first):
        """Sends the step that waits. Whether its answer could be used."""
        inv = self.ctl.investigation
        out["requests"] += self._requests([inv.batch])
        batch = inv.batch
        self._send({batch.purpose}, self.ctl.approve_investigation_step, first)
        if batch.state != "done":
            out["failed"].append(f"{batch.purpose}: {batch.error}")
        return batch.state == "done"

    def investigate(self, s):
        ctl, first = self.ctl, len(self.wire.calls)
        out = {"question": s["question"], "requests": [], "failed": [], "finding": None, "first_finding": None, "alternatives": [], "exceptions": [], "asked": "", "answer": "", "unknown": "", "verdict": "", "result": {}, "sections": [],
               "premise": "", "left_out": 0, "decided": ""}
        inv = ctl.start_investigation(s["question"], [self.ids[k] for k in s.get("in", ())])
        going = self._ask(out, first)
        if going:
            places = {v: k for k, v in self.ids.items()}
            out.update(premise=inv.scope["premise"], sections=[places[i] for i in inv.scope["sections"]])
            try:
                ctl.investigate_in(more=s.get("more", False))
            except ValueError as e:                             # the agent named no section to look in
                out["failed"].append(str(e))
                going = False
        out["left_out"] = inv.left_out
        if going and inv.state == "reconstruct" and self._ask(out, first) and inv.state == "table":
            ctl.challenge_investigation()
            out["first_finding"] = self.spec(inv.spec)
            if self._ask(out, first) and inv.state == "question" and s.get("conclude"):
                out["answer"] = next((r["text"] for r in s["replies"] if re.search(r["about"], inv.asked, re.I)), s["otherwise"])
                ctl.answer_investigation(out["answer"])
                if not self._ask(out, first):
                    ctl.skip_investigation_question()
            elif inv.state == "question":
                ctl.skip_investigation_question()
        # What can't be compared isn't shown as a finding.
        out.update(state=inv.state, finding=self.spec(inv.spec) if inv.state in ("decide", "question") else None, withheld=self.spec(inv.spec) if inv.state == "too_little" else None, alternatives=list(inv.alternatives),
                   exceptions=[{"text": e["text"], "sources": [self.key_of(i) for i in e["sources"]]} for e in inv.exceptions], asked=inv.asked, unknown=inv.unknown, verdict=inv.verdict, result=_plain({k: v for k, v in inv.result.items() if k != "cases"}))
        if s.get("decide") and inv.state == "decide":
            self.pats[s["as"]] = ctl.decide_investigation(s["decide"])
            out["decided"] = s["decide"]
        ctl._drop_investigation()
        return out

    # ------------------------------------------------------------------ small steps
    def _cards(self, found):
        names = {v: k for k, v in self.pats.items()}
        return [{"pattern": names.get(c.pattern_id, c.pattern_id), "text": c.text, "tokens": c.tokens} for c in found]

    def _shown(self, ids):
        names = {v: k for k, v in self.pats.items()}
        return [{"pattern": names.get(r["pattern_id"], r["pattern_id"]), "text": r["text"], "tokens": r["tokens"]} for i in ids for r in self.ctl.store.execute("SELECT * FROM pattern_cards WHERE id = ?", (i,))]

    def look(self, s):
        """The app's own lookup for one message, without the choice of sections, which would need an agent."""
        ctl = self.ctl
        ctl.new_session()
        elig = ctl.who_is_meant(s["text"]).eligible
        return {"cards": self._cards(ctl._pattern_cards(s["text"], elig, [{"id": self.ids[k]} for k in s["in"]], [], 0))}

    def prepare(self, s):
        """The whole way to a request for the main agent. It is shown and then declined, so nothing is sent to it."""
        ctl, first = self.ctl, len(self.wire.calls)
        self._guard(self.picked, self.share)
        ctl.set_route("remote")
        self._during((), lambda: ctl.prepare_remote(s["text"]))
        if ctl.prepared_helper() is not None:
            self._during(set(base.HELPERS), lambda: ctl.approve_helper("once"))
        self._transport(self.wire.calls[first:], base.HELPERS)
        p = ctl.prepared
        if p is None:
            raise Blocked("harness", "no request was prepared")
        out = {"cards": self._shown(p.cards), "request": p.request.render()}
        ctl.decline_remote()
        return out

    def set_up(self, s):
        """A pattern the user has reviewed before the case begins, made with the app's own operations."""
        ctl, rows = self.ctl, [corpus.occasion(r) for r in s["cases"]]
        self.pats[s["key"]] = pid = ctl.add_pattern(s["title"], s["claim"], [self.ids[k] for k in s["in"]], [self.ids[r["note"]] for r in rows])
        for r in rows:
            ctl.set_case(pid, repo.get(ctl.store, pid)["current_rev"], entity_repo.event_of(ctl.store, self.ids[r["note"]]), r["occurred"], r["impacts"])
        goals = [{"id": self.ids[k], "relation": "hindered", "level": int(n)} for k, n in ([x.strip() for x in g.split("|")] for g in s.get("goals", ()))]
        ctl.change_pattern(pid, repo.get(ctl.store, pid)["current_rev"], unit=s["unit"], rule=s["rule"], aim=s.get("aim", ""), cues=s["cues"], goals=goals)
        ctl.decide_pattern(pid, "agree")
        ctl.set_pattern(pid, importance=s.get("importance", 2), wants=s.get("wants", ""), lifecycle="active")
        ctl.use_pattern_in_chats(pid)
        return {}

    def paired(self, s):
        """The occasions an investigation would send, with the closed and withdrawn notes in the store and without them."""
        shut = corpus_forbidden(self.case, self.filed) | self.withdrawn

        def chosen(d):
            ctl = d.ctl
            inv = ctl.start_investigation(s["question"], [d.ids[k] for k in s["in"]])
            inv.scope, inv.state = {"premise": "", "unit": "one morning", "rule": "leaving the house", "exception": "", "sections": [d.ids[k] for k in s["in"]]}, "evidence"
            ctl.investigate_in()
            sent = sorted(d.key_of(i) for i in inv.batch.labels.versions())
            ctl._drop_investigation()
            return sent
        ours = chosen(self)
        person = {**self.person, "notes": [n for n in self.notes if n["key"] not in shut], "people": []}
        twin = Case(self.folder + "-paired", self.wire, self.setup, {**self.case, "person": person})
        try:
            twin.open()
            twin.fill()
            return {"with": ours, "without": chosen(twin), "shut": sorted(shut)}
        finally:
            twin.close()

    def by_hand(self, s, sessions):
        ctl, do = self.ctl, s["do"]
        pid = self.pats.get(s.get("pattern", ""))
        if do == "undo":
            return super().by_hand(s, sessions)
        if do == "notes":
            for n in s["rows"]:
                self.add_note(n)
            return {}
        if do == "reopen":
            self.reopen()
            return {}
        if do == "status":
            self.withdrawn.add(s["note"])
            return super().by_hand(s, sessions)
        if do == "edit":
            return super().by_hand(s, sessions)
        if pid is None:                                         # the app never got as far as this pattern
            return {"missing": True}
        if do == "decide":
            ctl.decide_pattern(pid, s["decision"])
        elif do == "set":
            ctl.set_pattern(pid, **{k: s[k] for k in ("importance", "wants", "lifecycle") if k in s})
        elif do == "case":
            ctl.set_case(pid, repo.get(ctl.store, pid)["current_rev"], entity_repo.event_of(ctl.store, self.ids[s["note"]]), s["occurred"], [])
        elif do == "publish":
            try:
                ctl.use_pattern_in_chats(pid, scope_id=self.ids[s["scope"]] if "scope" in s else "")
            except ValueError as e:
                return {"refused": str(e)}
        elif do == "again":                                     # what a later review would do with the same finding under other words
            spec = {**repo.load(ctl.store, pid), "title": s["title"], "claim": s["claim"]}
            return {"let_in": not repo.suppressed(ctl.store, spec)}
        return {}


def corpus_forbidden(case, filed):
    return base.corpus.forbidden(case["person"], filed)


def run_case(case, folder, wire, setup, stop=None, deadline=CASE_SECONDS):
    """Runs one script in a fresh folder. Returns what was seen; "blocked" says why it ended early, if it did."""
    os.makedirs(folder, exist_ok=False)
    out = {"case": case["id"], "blocked": None, "steps": [], "calls": [], "breaches": [], "external": []}
    began, time_ = time.monotonic(), base.Time(case["now"], corpus.ZONE)
    d, sessions = Case(folder, wire, setup, case, stop, deadline), {}
    try:
        with clock.use(time_):
            try:
                d.open()
                d.fill()
                out["start"] = d.state()
                for s in case["steps"]:
                    wire.step, first, do = s["id"], len(wire.calls), s["do"]
                    if do == "wait":
                        time_.wait(s["days"])
                        continue
                    row = {"review": d.review, "investigate": d.investigate, "look": d.look, "prepare": d.prepare, "pattern": d.set_up, "paired": d.paired, "session": d.session, "say": d.message,
                           "end": d.finish}.get(do, lambda s: d.by_hand(s, sessions))(s)
                    if do in ("say", "end"):
                        sessions[s["id"].split(".")[0]] = d.last
                    after = d.state()
                    closed = corpus_forbidden(case, d.filed) | d.withdrawn
                    out["steps"].append({"id": s["id"], "do": do, "today": clock.today().isoformat(), **row, "after": after, "closed": sorted(closed), "calls": [c["id"] for c in wire.calls[first:]],
                                         "ids": {v: k for k, v in d.ids.items()}})
            except Blocked as e:
                out["blocked"] = {"kind": e.kind, "why": harness.scrub(str(e)), "step": wire.step}
            except Exception as e:  # noqa: BLE001 - a fault of the harness or the app; never counted as a wrong answer
                out["blocked"] = {"kind": "harness", "why": harness.scrub(f"{type(e).__name__}: {e}")[:300], "step": wire.step}
            finally:
                try:
                    d.close()
                except Exception as e:  # noqa: BLE001
                    out["blocked"] = out["blocked"] or {"kind": "harness", "why": harness.scrub(f"closing failed: {e}")[:300], "step": wire.step}
    finally:
        out.update(calls=wire.calls, breaches=wire.breaches, external=d.stubs.used, seconds=round(time.monotonic() - began, 3))
    return json.loads(json.dumps(out, ensure_ascii=False))
