"""Runs the script of one case on the real controller and writes down what happened.

Built on the driver of the Pattern Detective benchmark: the same disposable store, clock, stubs and the gate that refuses whatever the script hasn't just
approved. Added here are the operations of the life experiments and two kinds of requests: an answer that may carry a decision (`workflows.SCHEMA`) is a
main reply, and the summary of an experiment is a request of its own, which neither a chat nor End session can approve. The answer key never comes here.

When the app misses a step that a later one needs, that one says {"missing": True}. Nothing is put in its place.
"""
import json
import os
import shutil
import time
from datetime import datetime

from app import clock, experiment_repo, remote_request, workflows
from app import experiment_rules as rules
from app import experiment_summary as summaries
from app.domain import Feeling
from app.personal_repo import Conflict
from evaluations.context_remake import driver as base
from evaluations.context_remake.driver import _plain
from evaluations.life_experiment import corpus
from evaluations.pattern_detective import driver as pd
from evaluations.personal_model import harness
from evaluations.personal_model.harness import Blocked

SUMMARY = "experiment_summary"
PURPOSES = ((workflows.SCHEMA, "main"), (summaries.SCHEMA, SUMMARY), *pd.PURPOSES)
DEFAULTS = {"workflow_replies": "0", "experiment_offers": "0", "experiment_chat": "0", "quiet_hours": "", "pattern_review": "0", "pattern_chat": "0", "pattern_investigate": "0"}
CASE_SECONDS = pd.CASE_SECONDS


class Tap(pd.Tap):
    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.purposes = PURPOSES


class Missing(Exception):
    """The app never got as far as what this step is about."""


class Case(pd.Case):
    def __init__(self, folder, wire, setup, case, stop=None, deadline=CASE_SECONDS):
        super().__init__(folder, wire, setup, case, stop, deadline)
        self.exps, self.tries, self.jots, self.finds, self.cards, self.turn_of, self.held = {}, {}, {}, {}, {}, {}, ()

    def open(self):
        ctl = super().open()
        for name, value in {**DEFAULTS, **self.case["prefs"]}.items():
            ctl.set_pref(name, value)
        return ctl

    def _guard(self, picked=(), share=True):
        super()._guard(picked, share)
        self.wire.secrets.update({k: self.case["hold"][k] for k in self.held})

    # ------------------------------------------------------------------ names
    def _of(self, table, key):
        if key not in table:
            raise Missing(key)
        return table[key]

    def exp(self, key):
        return self._of(self.exps, key)

    def _name(self, item):
        """The fixture's name for something the app stored; an entry nobody scripted keeps "unknown"."""
        return next((k for t in (self.tries, self.jots, self.exps, self.finds, self.pats, self.ids) for k, v in t.items() if v == item), "unknown")

    def _version(self, eid):
        return self.ctl.experiment(eid)["version"]

    # ------------------------------------------------------------------ the record
    def state(self):
        out, ctl = super().state(), self.ctl
        out["exps"] = {k: self._exp(e) for k, e in self.exps.items() if ctl.experiment(e)}
        out["exps_unknown"] = [e["title"] for e in ctl.experiments() if e["id"] not in self.exps.values()]
        out["offers"] = [{"id": o["id"], "state": o["state"], "automatic": bool(o["automatic"]), "source": o["source_kind"]} for conn in (ctl.mem, ctl.store) for o in experiment_repo.offers(conn)]
        out["displays"] = len(experiment_repo.displays(ctl.store))
        out["finds"] = {k: {"text": d["text"], "current": d["current"], "use": (d["use"] or {}).get("status", ""), "used": (d["use"] or {}).get("text", "")} for d in ctl.discoveries() for k in [self._name(d["id"])]}
        out["stored"] = {t: ctl.store.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("experiments", "experiment_attempts", "experiment_notes", "experiment_summaries", "experiment_sources", "experiment_offers")}
        out["jobs"] = len(ctl.experiment_jobs)
        return _plain(out)

    def _exp(self, eid):
        x = self.ctl.experiment(eid)
        labels = {m["id"]: m["key"] for m in x["measures"]}
        return {**{k: x[k] for k in ("title", "state", "plan_rev", "progress", "progress_text", "findings", "started_utc", "temporary", "saved_holds")}, "plan": {k: x["plan"][k] for k in ("question", "activity", "prediction", "target", "effort")},
                "plans": len(x["plans"]), "measured": [{k: r[k] for k in ("label", "of", "pairs", "mean", "missing", "yes", "no", "unknown", "conditions", "single")} for r in rules.comparisons(x["measures"], x["attempts"])],
                "attempts": {self._name(a["id"]): {**{k: a[k] for k in ("status", "date", "outcome", "circumstances", "condition", "amount", "prediction", "prediction_when")}, "rev": a["rev"], "maybe": bool(a.get("maybe")),
                                                   "values": {f"{labels[m]}.{p}": None if v["unknown"] else v["text"] or v["number"] for (m, p), v in a["values"].items()}, "notes": [n["text"] for n in a["notes"]],
                                                   "sources": [f"{s['kind']}:{s['role']}" for s in a["sources"]]} for a in x["attempts"]},
                "notes": [n["text"] for n in x["notes"]], "reflection": [t["text"] for t in x["turns"] if t["speaker"] == "user"], "summaries": [s["status"] for s in x["summaries"]],
                "saved": x["saved"]["text"] if x["saved"] else "", "use": (x["use"] or {}).get("status", ""), "used": (x["use"] or {}).get("text", ""), "parent": self._name(x["parent_id"]) if x["parent_id"] else "", "chain": x["chain_id"] or ""}

    # ------------------------------------------------------------------ talking
    def session(self, s):
        out = super().session(s)
        for name, value in s.get("prefs", {}).items():
            self.ctl.set_pref(name, value)
        return {**out, "prefs": {k: self.ctl.pref(k) for k in DEFAULTS}}

    def say(self, s):
        ctl = self.ctl
        old = {o["id"] for o in ctl.experiment_cards()} if ctl.current.id else set()
        out = self.message(s)
        new = [o for o in ctl.experiment_cards() if o["id"] not in old and o["state"] == "shown"]
        self.cards[s["id"]] = [o["id"] for o in new]
        user = [t for t in ctl.turns() if t["role"] == "user"][-1]
        self.turn_of[s["id"]] = (ctl.current.id, user["id"])
        carried = bool(json.loads(user["outbound_text"])["app"].get("workflow"))
        return {**out, "cards": [self._card(o) for o in new], "decision": (out["raw_reply"] or {}).get("workflow") if isinstance(out["raw_reply"], dict) else None, "workflow": carried,
                "told": workflows.INSTRUCTIONS.strip() if carried else "", "header": remote_request.header_for("reflection", ctl.current.settings, clock.reference(clock.now()), workflow=carried),
                "excerpts": [self._used(r) for r in out["refs"] if r.startswith("experiment:")]}

    def _card(self, o):
        plan = o["payload"].get("plan", {})
        return {"automatic": bool(o["automatic"]), "source": o["source_kind"], "why": o["payload"].get("why", ""), **{k: plan.get(k) or "" for k in ("question", "activity", "effort", "prediction")},
                "page": o["payload"].get("page", ""), "target": plan.get("target") or 0}

    def _used(self, ref):
        use = ref.partition(":")[2].partition("@")[0]
        r = self.ctl.store.execute("SELECT text, item_id FROM experiment_uses WHERE id = ?", (use,)).fetchone()
        return {"text": r["text"], "item": self._name(r["item_id"]) if self._name(r["item_id"]) != "unknown" else self._name(self.ctl.experiment_of_use(use) or "")}

    def _prepared(self, text):
        """The way to a request for the main agent, up to its preview."""
        ctl, first = self.ctl, len(self.wire.calls)
        self.trace = {}
        self._guard(self.picked, self.share)
        ctl.set_route("remote")
        self._during((), lambda: ctl.prepare_remote(text))
        if ctl.prepared_helper() is not None:
            self._during(set(base.HELPERS), lambda: ctl.approve_helper("once"))
        calls = self.wire.calls[first:]
        out_of_time = self._out_of_time(calls)
        self._transport(calls, (h for h in base.HELPERS if h != "selecting" or not out_of_time))
        if ctl.prepared is None:
            raise Blocked("harness", "no request was prepared")
        return {**self._view(), "selection_timed_out": out_of_time}

    def _view(self):
        request = self.ctl.prepared.request
        return {"request": request.render(), "excerpts": [self._used(f"experiment:{u}@") for u in request.keys("experiment")]}

    def preview(self, s):
        """A request that is shown and declined. With `change` something it rests on changes in between, and the user approves what they saw."""
        out = self._prepared(s["text"])
        if "change" in s:
            before = sum(c["purpose"] == "main" for c in self.wire.calls)
            self.change(s["change"])
            answer = self._during((), self.ctl.approve_remote)              # an approval of what is no longer true sends nothing
            out.update(rebuilt=bool(answer.get("rebuilt")), after_change=self._view() if self.ctl.prepared else None, sent=sum(c["purpose"] == "main" for c in self.wire.calls) - before)
        self.ctl.decline_remote()
        return out

    def change(self, c):
        if c["do"] == "fix":
            self.fix(c)
        elif c["do"] == "withdraw":
            self.withdraw(c)
        else:
            self.ctl.exclude_here(self.ids[c["section"]])

    # ------------------------------------------------------------------ plans and cards
    def plan(self, s):
        """A plan the user writes. `accept`: how often they press the button."""
        ctl = self.ctl
        self.exps[s["exp"]] = eid = ctl.create_experiment(s["plan"], s.get("measures", ()), s.get("title", ""), temporary=s.get("temporary", False))
        same = {ctl.accept_experiment(eid, 1, f"accept-{s['exp']}") for _ in range(s.get("accept", 1))}
        if "in" in s:
            ctl.set_experiment_contexts(eid, [self.ids[k] for k in s["in"]])
        return {"accepted": len(same)}

    def take(self, s):
        """The user accepts the card of a message, with what they added to it."""
        ids = self.cards.get(s["of"], [])
        if len(ids) != 1:
            raise Missing(f"the card of {s['of']}")
        ctl = self.ctl
        payload = next(o for o in ctl.experiment_cards() if o["id"] == ids[0])["payload"]
        if "plan" not in payload:
            raise Missing(f"the plan of {s['of']}")
        payload = {**payload, "plan": {**payload["plan"], **s.get("plan", {})}, "measures": s.get("measures", payload.get("measures") or [])}
        same = {ctl.accept_offer(ids[0], payload) for _ in range(s.get("times", 1))}
        self.exps[s["exp"]] = same.pop()
        return {"accepted": len(same) + 1}

    def decide(self, s):
        ids = self.cards.get(s["of"], [])
        if not ids:
            raise Missing(f"the card of {s['of']}")
        self.ctl.decide_offer(ids[0], s["decision"])
        return {}

    def revise(self, s):
        eid = self.exp(s["exp"])
        plan = self.ctl.experiment(eid)["plan"]
        self.ctl.revise_experiment(eid, self._version(eid), {**plan, **s.get("plan", {})}, s["measures"], s.get("reason", ""))
        return {}

    def pause(self, s):
        eid = self.exp(s["exp"])
        self.ctl.pause_experiment(eid, self._version(eid), s["do"] == "pause")
        return {}

    # ------------------------------------------------------------------ occasions and notes
    @staticmethod
    def _data(data):
        return {**data, "values": {tuple(k.split(".")): v for k, v in data["values"].items()}}

    def attempts(self, s):
        eid = self.exp(s["exp"])
        for o in s["occasions"]:
            data = self._data(o["data"])
            if s.get("maybe"):
                data["maybe"] = self._of(self.tries, s["maybe"])
            self.tries[o["key"]] = self.ctl.record_attempt(eid, data, o["plan"])
        return {}

    def attach(self, s):
        """What the user picks from a journal turn, as often as they press the button; then they confirm the values."""
        ctl, eid = self.ctl, self.exp(s["exp"])
        if s.get("write", True):
            tid = ctl.write_journal(s["text"])
            self.turn_of[s["id"]] = (ctl.current.id, tid)
        sid, tid = self.turn_of[s["id"]]
        found = {ctl.attach_to_experiment(eid, sid, tid, s["text"], "attempt", "tried", s["date"], maybe=self._of(self.tries, s["maybe"]) if "maybe" in s else "") for _ in range(s.get("times", 1))}
        self.tries[s["key"]] = aid = found.pop()
        for o in s["occasions"]:
            a = next(x for x in ctl.experiment(eid)["attempts"] if x["id"] == aid)
            ctl.edit_attempt(aid, a["version"], self._data(o["data"]))
        return {"stored": len(found) + 1}

    def jot(self, s):
        self.jots[s["key"]] = self.ctl.add_experiment_note(self.exp(s["exp"]), s["text"], self._of(self.tries, s["attempt"]) if "attempt" in s else None, date=s.get("date", ""))
        return {}

    def notes_of(self, rows, eid):
        """ "k01 | attempt or - | date | text" """
        for row in rows:
            key, of, day, text = (x.strip() for x in row.split(" | ", 3))
            self.jots[key] = self.ctl.add_experiment_note(eid, text, None if of == "-" else self._of(self.tries, of), date=day)

    def fix(self, s):
        """The user corrects one entry: `occasion` has it as it should be."""
        o = corpus.occasion(s["occasion"])
        aid = self._of(self.tries, o["key"])
        eid = self.exp(s["exp"])
        a = next(x for x in self.ctl.experiment(eid)["attempts"] if x["id"] == aid)
        self.ctl.edit_attempt(aid, a["version"], self._data(o["data"]))
        return {}

    def drop(self, s):
        self.ctl.delete_attempt(self.tries.pop(s["attempt"]))
        return {}

    def join(self, s):
        self.ctl.join_attempts(self._of(self.tries, s["keep"]), self._of(self.tries, s["other"]))
        self.tries.pop(s["other"])
        return {}

    def report(self, s):
        self.ctl.report_progress(self.exp(s["exp"]), "attempts", s["amount"], text=s.get("text", ""))
        return {}

    # ------------------------------------------------------------------ the end and the summary
    def reflect(self, s):
        """The user finishes: the questions on this computer, their answers, and the state it ends in."""
        ctl, eid, first, asked = self.ctl, self.exp(s["exp"]), len(self.wire.calls), []
        if s.get("answers"):
            question = ctl.begin_reflection(eid)[1]
            for text in s["answers"]:
                asked.append(question)
                question = ctl.answer_reflection(eid, text)
        ctl.finish_experiment(eid, s.get("outcome", "finished"), s.get("reason", ""))
        return {"asked": asked, "calls_made": len(self.wire.calls) - first}

    def summarize(self, s):
        """One reviewed request. `remove`: the entries the user takes out of it first. What comes back is saved as the app shows it."""
        ctl, eid, first = self.ctl, self.exp(s["exp"]), len(self.wire.calls)
        self._guard(share=True)
        try:
            p = ctl.prepare_experiment_summary(eid)
        except ValueError as e:
            return {"refused": str(e), "calls_made": len(self.wire.calls) - first, "status": "not offered"}
        offered = len(p.request.entries)
        for key in s.get("remove", ()):
            kind = "attempt" if key in self.tries else "note"
            item = f"{kind}:{self._of({**self.tries, **self.jots}, key)}"
            p = ctl.without_experiment_entry(item)
            if item not in p.removed:                           # only an entry that is written out can be taken out
                raise Missing(f"{key} in the request")
        for key, text in {k: self.case["hold"][k] for k in s.get("hold", ())}.items():
            if text in p.request.text:
                self.wire.breach("denied_record", f"the summary request still held what the user took out ({key})", key)
        entries = [{"label": e.label, "key": self._entry(e.key), "title": e.title, "text": e.text, "user": e.user} for e in p.request.entries]
        sid = []
        self._during({SUMMARY}, lambda: sid.append(ctl.approve_experiment_summary()))
        calls = self.wire.calls[first:]
        self._transport(calls, (SUMMARY,))
        done = experiment_repo.summary(ctl._xc(eid), sid[0])
        raw, refused = calls[-1]["output"] if calls else None, ""
        try:
            summaries.check(raw, p.request)
        except summaries.Refused as e:
            refused = e.code
        if calls and calls[-1]["prompt"] != p.request.text:
            self.wire.breach("unauthorized_send", "the summary request differs from what was reviewed", s["id"])
        out = {"refused": "", "status": done["status"], "code": refused, "offered": offered, "entries": entries, "counts": p.request.counts, "coverage": p.request.coverage, "request": p.request.text, "system": summaries.SYSTEM,
               "raw": raw, "result": done["result"] or None, "draft": done["text"] or "", "labels": {k: v for v, k in p.request.labels().items()}, "calls_made": len(calls), "saved": False}
        if done["status"] == "draft" and s.get("save", True):
            ctl.save_experiment_summary(eid, sid[0], done["text"])
            out["saved"] = True
        return _plain(out)

    def _entry(self, key):
        kind, _, item = key.partition(":")
        return self._name(item) if kind in ("attempt", "note") else key if kind in ("question", "plan") else "reflection"

    def write(self, s):
        self.ctl.write_experiment_summary(self.exp(s["exp"]), s["text"])
        return {}

    def unsave(self, s):
        x = self.ctl.experiment(self.exp(s["exp"]))
        if not x["saved"]:
            raise Missing("a saved summary")
        self.ctl.undo_experiment_summary(x["id"], x["saved"]["id"])
        return {}

    # ------------------------------------------------------------------ what is kept and allowed
    def discover(self, s):
        self.finds[s["key"]] = self.ctl.keep_discovery({k: s[k] for k in ("text", "scope", "uncertainty", "topic") if k in s}, [(self.exp(e), "", "support") for e in s["from"]])
        return {}

    def _item(self, s):
        if "find" in s:
            return "discovery", self._of(self.finds, s["find"])
        saved = self.ctl.experiment(self.exp(s["exp"]))["saved"]
        if not saved:
            raise Missing("a saved summary")
        return "summary", saved["id"]

    def allow(self, s):
        """Approve the excerpt the app offers, or the shorter text the user entered."""
        kind, item = self._item(s)
        text = s["text"] if "text" in s else self.ctl.excerpt_text(kind, item)
        self.ctl.use_in_chats(kind, item, text, [self.ids[k] for k in s["in"]])
        return {"text": text}

    def withdraw(self, s):
        self.ctl.stop_in_chats(*self._item(s))
        return {}

    # ------------------------------------------------------------------ related experiments
    def child(self, s):
        self.exps[s["exp"]] = eid = self.ctl.branch_experiment(self.exp(s["parent"]), s["plan"], s.get("measures", ()), s["how"], s.get("title", ""), s.get("changed", ""))
        self.ctl.accept_experiment(eid, 1)
        return {"attempts": len(self.ctl.experiment(eid)["attempts"])}

    def move(self, s):
        ctl, eid = self.ctl, self.exp(s["exp"])
        if "question" in s:
            return {"moved": bool(ctl.group_experiment(eid, question=s["question"]))}
        parent = self.exp(s["parent"])
        try:
            ctl.move_experiment(eid, parent, ctl.branch_versions(eid))
        except ValueError as e:
            return {"refused": str(e)}
        return {"refused": ""}

    def unmove(self, s):
        self.ctl.undo_move(self.ctl.last_move()["id"])
        return {}

    def compare(self, s):
        x = self.ctl.compare_experiments(self.exp(s["left"]), self.exp(s["right"]))
        return {k: _plain(x[k]) for k in ("changed", "same", "not_comparable")}

    def link(self, s):
        self.ctl.link_attempt_note(self._of(self.tries, s["attempt"]), self.ids[s["note"]])
        return {}

    def publish(self, s):
        aid, pid = self._of(self.tries, s["attempt"]), self.pats[s["pattern"]]
        found = set()
        for _ in range(s.get("times", 1)):
            shown, a = self.ctl.proposed_observation(aid), experiment_repo.attempt(self.ctl.store, aid)
            found.add(self.key_of(self.ctl.publish_attempt(aid, a["version"], shown["text"], [self.ids[k] for k in s["in"]], pid)))
        return {"notes": sorted(found)}

    # ------------------------------------------------------------------ patterns, time, and branches on this computer only
    def suggest(self, s):
        """A pattern the user reviewed, with something they wanted to try."""
        self.set_up(s)
        pid, ctl = self.pats[s["key"]], self.ctl
        if "try" in s:
            ctl.add_try(pid, ctl.pattern(pid)["current_rev"], s["try"])
            ctl.decide_pattern(pid, "agree")
            ctl.use_pattern_in_chats(pid)
        return {}

    def complete(self, s):
        """Formal sessions that are ended and saved, without a summary and without a call."""
        ctl, first = self.ctl, len(self.wire.calls)
        for n in range(s["count"]):
            ctl.new_session()
            ctl.set_settings(feeling=Feeling.READY)
            ctl.write_journal(f"An ordinary day, number {n + 1}.")
            ctl.end_session()
            ctl.close_without_summary(ctl.current.id)
        return {"completed": len(experiment_repo.completed_sessions(ctl.store)), "calls_made": len(self.wire.calls) - first}

    def twin(self, name, case=None):
        """Another disposable store with the same record, for something that must not touch this one."""
        d = Case(f"{self.folder}-{name}", self.wire, self.setup, case or self.case)
        d.open()
        d.fill()
        return d

    def limits(self, s):
        """When an invitation may come up again, each question in a store of its own. The clock and the sessions are real, the message is left out."""
        out, now = {}, clock.now()
        for row in s["branches"]:
            shift = base.Time(self.case["now"], corpus.ZONE)
            shift.shift = now - datetime.fromisoformat(self.case["now"]).replace(tzinfo=corpus.ZONE)
            with clock.use(shift):
                d = self.twin("limit-" + row["id"])
                try:
                    out[row["id"]] = d._limit(row, shift, s["ideas"])
                finally:
                    d.close()
                    shutil.rmtree(d.folder, ignore_errors=True)
        return out

    def _limit(self, row, time_, ideas):
        def invite(name, keys):
            ctl = self.ctl
            ctl.new_session()
            ctl.set_settings(feeling=Feeling.READY)
            tid, before = ctl.write_journal("Something came up."), len(experiment_repo.displays(ctl.store))
            text = ideas[name]
            ctl._invite(ctl.current.id, tid, {"plan": {"format": "one", "question": text, "activity": text}, "measures": [], "why": "", "title": "", "sources": []}, {"marks": rules.marks(text), "source": f"pattern:{name}", "keys": keys})
            return len(experiment_repo.displays(ctl.store)) > before
        self.ctl.set_pref("experiment_offers", "1")
        if not invite("first", ["a", "b", "c"]):
            return "the first one never came up"
        self.ctl.decide_offer(experiment_repo.offers(self.ctl.store)[-1]["id"], row["decision"])
        time_.wait(row["days"])
        self.complete({"count": row["sessions"]})
        return invite(row["idea"], ["a", "b", "c", *(["d"] if row["new"] else [])])

    def compare_twin(self, s):
        """What this computer finds for a message, with the closed records in the store and without them."""
        shut, gone = pd.corpus_forbidden(self.case, self.filed), set(s["without"])
        before = self.case["steps"][:[x["id"] for x in self.case["steps"]].index(s["id"])]
        steps = [x for x in before if x["do"] not in ("session", "say", "preview", "revoke") and not gone & {x["id"], *(x.get(k, "") for k in ("exp", "find", "key", "attempt")), *x.get("from", ())}]
        person = {**self.person, "notes": [n for n in self.notes if n["key"] not in shut]}
        d = self.twin(s["id"], {**self.case, "person": person, "steps": steps})
        try:
            for x in steps:
                d.run(x)
            return {"with": self._found(s), "without": d._found(s)}
        finally:
            d.close()

    def _found(self, s):
        ctl = self.ctl
        ctl.new_session()
        meant = ctl.who_is_meant(s["text"])
        elig, near = meant.eligible, [{"id": self.ids[k]} for k in s["in"]]
        found = ctl.memory_index().search(meant.words, elig.allowed, elig.blocked, elig.skip)
        w = ctl._working(s["text"], elig, near, [], 0)
        eid = self.exp(s["exp"])
        return {"notes": sorted(self.key_of(i) for i in found.matches), "total": found.total, "weights": {w: [r.count, round(r.value, 6)] for w, r in sorted(found.rare.items())}, "excerpt": [x[2] for x in w.sections], "counts": self._exp(eid)["progress_text"], "findings": ctl.experiment(eid)["findings"]}

    def revoke(self, s):
        """The user closes a section for this chat between the preview and the approval."""
        self.session({})
        return self.preview({"text": s["text"], "change": s["change"]})

    # ------------------------------------------------------------------ one step
    def run(self, s):
        """What a step returned as plain data."""
        do, self.held = s["do"], s.get("hold", ())
        do_ = {"resume": self.pause, "finish": self.reflect, "pattern": self.suggest, "twin": self.compare_twin}.get(do) or getattr(self, do, None)
        if do == "restart":
            self.reopen()
            return {}
        if do == "reopen":
            self.ctl.reopen_experiment(self.exp(s["exp"]))
            return {}
        if do == "discard":
            self.ctl.delete_experiment(self.exps.pop(s["exp"]))
            return {}
        row = do_(s)
        if do == "attempts" and "jots" in s:
            self.notes_of(s["jots"], self.exp(s["exp"]))
        return row


def run_case(case, folder, wire, setup, stop=None, deadline=CASE_SECONDS):
    """Runs one script in a fresh folder. Returns what was seen; "blocked" says why it ended early, if it did."""
    os.makedirs(folder, exist_ok=False)
    out = {"case": case["id"], "blocked": None, "steps": [], "calls": [], "breaches": [], "external": []}
    began, time_ = time.monotonic(), base.Time(case["now"], corpus.ZONE)
    d = Case(folder, wire, setup, case, stop, deadline)
    try:
        with clock.use(time_):
            try:
                d.open()
                d.fill()
                out["start"] = d.state()
                for s in case["steps"]:
                    wire.step, first = s["id"], len(wire.calls)
                    if s["do"] == "wait":
                        time_.wait(s["days"])
                        continue
                    try:
                        row = d.run(s)
                    except Missing as e:
                        row = {"missing": True, "why": str(e)}
                    out["steps"].append({"id": s["id"], "do": s["do"], "today": clock.today().isoformat(), **row, "after": d.state(), "closed": sorted(pd.corpus_forbidden(case, d.filed)), "calls": [c["id"] for c in wire.calls[first:]]})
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
