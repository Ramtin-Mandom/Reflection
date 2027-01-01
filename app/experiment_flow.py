"""Controller part: life experiments (`docs/blueprint/life_experiment_plan.md`). Rules are in `experiment_rules.py`, storage in `experiment_repo.py`.

- **The notebook** works without an agent and without a chat. Accepting a plan is an intention; only the user's report makes an occasion.
- **The end** is saved on this computer first. A summary is one reviewed request to the sub-agent, sent once and never again by itself. An answer that comes
  late, or about entries that changed meanwhile, isn't used.
- **In a chat** ("experiment_chat") at most one text the user approved for chats is added, visible and removable in the request preview, and checked
  again right before it is sent.
- **Invitations** ("experiment_offers") are off at first, chosen on this computer, and shown under limits shared with other workflows.
  Cards live in `experiment_offers`, never among the proposals the phone lists.

An experiment started from a session-only chat stays in memory (`self.mem`) until the user saves it to this device.
"""
import hashlib
import json
from dataclasses import dataclass, field

from app import clock, db, goals_repo, ledger, pattern_repo, personal_repo, recall, safety, workflows
from app import experiment_repo as repo
from app import experiment_rules as rules
from app import experiment_summary as summaries
from app import pattern_rules
from app import sessions_repo as srepo
from app.cancel import Cancelled
from app.personal_repo import Conflict

TIMEOUT = 300
OPENING, UNTRIED = "What are your thoughts on this?", "What would you like to remember about why this didn't happen?"
ORDER = {"active": 0, "paused": 1, "draft": 2, "finished": 3, "abandoned": 4}
WRAPPER_TOKENS = 40


@dataclass
class PreparedSummary:
    """A summary request waiting for the user. It is worked out again whenever an entry is taken out."""
    experiment_id: str
    finish_id: str
    destination: dict
    request: summaries.Request
    removed: tuple = ()
    question: str = ""


@dataclass
class Job:
    summary_id: str
    experiment_id: str
    finish_id: str
    conn: object
    token: object = None
    sent: bool = False
    request: summaries.Request = None


@dataclass
class Working:
    """What goes from the experiments and the visits into one prepared message."""
    uses: tuple = ()
    results: tuple = ()
    sections: list = field(default_factory=list)


class ExperimentMixin:
    experiment_prepared = None

    def _start_experiments(self):
        """Once per database: a request that was under way when the app ended may have arrived. It is never sent again by itself."""
        with self.store:
            self.store.execute("UPDATE experiment_summaries SET status = 'unknown' WHERE status = 'running'")
            repo.expire_offers(self.store)

    def _xc(self, eid):
        return self.mem if repo.get(self.mem, eid) else self.store

    def _xw(self, eid, write, *args, **kw):
        """One change in one transaction, then the pages hear of it."""
        conn = self._xc(eid)
        with conn:
            out = write(conn, *args, **kw)
        self.listener(self._event("experiment_changed", data={"id": eid}))
        return out

    def _owner(self, table, item_id):
        for conn in (self.mem, self.store):
            r = conn.execute(f"SELECT experiment_id FROM {table} WHERE id = ?", (item_id,)).fetchone()
            if r:
                return r[0]
        raise Conflict("This entry no longer exists")

    # ------------------------------------------------------------------ reading
    def experiments(self):
        """One row per experiment for the lists, open ones first."""
        out = []
        for conn in (self.mem, self.store):
            for e in repo.listed(conn):
                attempts, f = repo.attempts_of(conn, e["id"]), repo.finish_of(conn, e["id"])
                p = rules.progress(e, attempts, repo.reported(conn, e["id"]))
                states = [s["status"] for s in repo.summaries_of(conn, f["id"])] if f else []
                out.append({**e, "temporary": conn is self.mem, "progress": p, "progress_text": rules.progress_text(p), "fraction": rules.fraction(p),
                            "reflecting": bool(f and not f["closed_utc"]), "summary": next((s for s in ("saved", "running", "draft", "unknown", "failed") if s in states), "")})
        return sorted(out, key=lambda e: ORDER[e["state"]])

    def experiment(self, eid):
        """One experiment with everything its page shows, or None."""
        conn = self._xc(eid)
        e = repo.get(conn, eid)
        if e is None:
            return None
        plan, measures, attempts, told = repo.plan_of(conn, eid), repo.measures_of(conn, eid), repo.attempts_of(conn, eid), repo.reported(conn, eid)
        p, f, up = rules.progress(plan, attempts, told), repo.finish_of(conn, eid), repo.parents(conn, e["chain_id"]) if e["chain_id"] else {}
        path = [{k: x[k] for k in ("id", "title", "state")} for x in (repo.get(conn, i) for i in reversed(rules.ancestors(up, eid))) if x]
        done = repo.summaries_of(conn, f["id"]) if f else []
        saved = next((s for s in done if s["status"] == "saved"), None)
        return {**e, "temporary": conn is self.mem, "plan": plan, "plans": [x for x in (repo.plan_of(conn, eid, r) for r in range(1, e["plan_rev"] + 1)) if x], "measures": measures,
                "attempts": attempts, "notes": repo.notes_of(conn, eid), "reported": told, "progress": p, "progress_text": rules.progress_text(p), "fraction": rules.fraction(p),
                "findings": rules.findings(measures, attempts), "sources": self._source_names(repo.sources_of(conn, eid)), "finish": f, "turns": repo.turns_of(conn, f["id"]) if f else [],
                "finishes": repo.finishes_of(conn, eid), "summaries": done, "saved": saved, "saved_holds": bool(saved) and repo.inputs_hold(conn, eid, saved["inputs"]),
                "use": repo.use_of(conn, "summary", saved["id"]) if saved else None, "path": path, "chain": repo.chain(conn, e["chain_id"]) if e["chain_id"] else None,
                "children": repo.children(conn, eid), "links": repo.links_of(conn, eid), "running": any(j.experiment_id == eid for j in self.experiment_jobs.values())}

    def _source_names(self, sources):
        for s in sources:
            kind, i = s["kind"], s["source_id"]
            if kind == "context":
                s["name"] = next((c["name"] for c in self.store.execute("SELECT name FROM contexts WHERE id = ?", (i,))), "a deleted context")
            elif kind == "goal":
                s["name"] = (goals_repo.get_goal(self.store, i) or {}).get("text", "a deleted goal")
            elif kind == "pattern":
                spec = pattern_repo.load(self.store, i)
                s["name"] = spec["title"] if spec else "a deleted pattern"
            else:
                s["name"] = {"turn": "a message in a chat", "observation": "one of your notes"}.get(kind, kind)
        return sources

    def experiment_edits(self, item_id):
        return [x for conn in (self.mem, self.store) for x in repo.edits_of(conn, item_id)]

    def search_experiments(self, query, rows=None):
        """By question, activity, title, context, pattern or goal. On this computer only."""
        words, out = query.casefold().split(), []
        for e in rows if rows is not None else self.experiments():
            linked = " ".join(s["name"] for s in self._source_names(repo.sources_of(self._xc(e["id"]), e["id"]))) if words else ""
            text = f"{e['title']} {e['question']} {e['activity']} {e['chain_question'] or ''} {linked}".casefold()
            if all(w in text for w in words):
                out.append(e)
        return out

    # ------------------------------------------------------------------ plans
    def experiment_prefill(self, kind="", source_id="", strategy=""):
        """A plan to start from: {"plan", "measures", "sources"}. It links to the pattern or the goal and changes neither."""
        plan, sources = {"format": "one", "question": "", "activity": ""}, []
        if kind == "pattern":
            spec, p = pattern_repo.load(self.store, source_id), pattern_repo.get(self.store, source_id)
            if spec is None:
                raise Conflict("This pattern no longer exists")
            tried = next((t for t in spec["tries"] if t["strategy"] == strategy), {})
            plan.update(format="opportunity", question=f"What happens if I try this: {strategy}?" if strategy else f"Does this hold: {spec['claim']}?"[:600], activity=strategy, belief=spec["claim"][:600],
                        prediction=tried.get("prediction", ""))
            sources = [{"kind": "pattern", "id": source_id, "version": p["current_rev"], "detail": strategy}] + [{"kind": "context", "id": c["id"]} for c in spec["contexts"] if c["relation"] == "include"]
        elif kind == "goal":
            g = goals_repo.get_goal(self.store, source_id)
            if g is None:
                raise Conflict("This goal no longer exists")
            plan["question"] = f"What gets in the way of “{g['text']}”?"[:600]
            sources = [{"kind": "goal", "id": source_id}] + [{"kind": "context", "id": c} for c in goals_repo.goal_context_ids(self.store, source_id)]
        elif kind == "chat":
            plan["question"] = " ".join(strategy.split())[:600]
        return {"plan": plan, "measures": [], "sources": sources}

    def create_experiment(self, plan, measures=(), title="", origin="user", sources=(), temporary=False):
        conn = self.mem if temporary else self.store
        with conn:
            eid = repo.create(conn, plan, measures, title, origin, sources)
        self.listener(self._event("experiment_changed", data={"id": eid}))
        return eid

    def save_experiment_draft(self, eid, version, plan, measures, title=""):
        self._xw(eid, repo.save_draft, eid, version, plan, measures, title)

    def accept_experiment(self, eid, version, key=None):
        return self._xw(eid, repo.accept, eid, version, key or f"{eid}:{version}")

    def revise_experiment(self, eid, version, plan, measures, reason="", title=""):
        return self._xw(eid, repo.revise, eid, version, plan, measures, reason, title)

    def pause_experiment(self, eid, version, paused=True):
        self._xw(eid, repo.set_state, eid, version, "paused" if paused else "active")

    def set_experiment_contexts(self, eid, context_ids, attempt_id=None):
        self._xw(eid, repo.set_contexts, eid, context_ids, attempt_id)

    def keep_experiment(self, eid):
        """Saves an experiment from a session-only chat to this device, without a trace of that chat."""
        if self._xc(eid) is not self.mem:
            return
        self._cancel_experiment_jobs(eid)
        with self.store:
            repo.copy(self.mem, self.store, eid)
        with self.mem:
            repo.delete(self.mem, eid)
        self.listener(self._event("experiment_changed", data={"id": eid}))

    def delete_experiment(self, eid, reattach=False):
        self._cancel_experiment_jobs(eid)
        self._xw(eid, repo.delete, eid, reattach)

    # ------------------------------------------------------------------ occasions and notes
    def record_attempt(self, eid, data, plan_rev=None, key=None):
        return self._xw(eid, repo.record, eid, data, plan_rev, (), key)

    def edit_attempt(self, aid, version, data):
        return self._xw(self._owner("experiment_attempts", aid), repo.edit_attempt, aid, version, data)

    def join_attempts(self, aid, other):
        self._xw(self._owner("experiment_attempts", aid), repo.join_attempts, aid, other)

    def keep_attempts_apart(self, aid):
        a = repo.attempt(self._xc(self._owner("experiment_attempts", aid)), aid)
        fields = {k: a[k] for k in ("status", "date", "condition", "amount", "effort", "prediction", "outcome", "circumstances")}
        self.edit_attempt(aid, a["version"], {**fields, "maybe": "", "values": self._raw_values(a)})

    def _raw_values(self, a):
        keys = {m["id"]: (m["key"], m["type"]) for m in repo.measures_of(self._xc(a["experiment_id"]), a["experiment_id"])}
        return {(keys[m][0], p): None if v["unknown"] else v["text"] if v["number"] is None else bool(v["number"]) if keys[m][1] == "yesno" else v["number"] for (m, p), v in a["values"].items()}

    def delete_attempt(self, aid):
        self._xw(self._owner("experiment_attempts", aid), repo.delete_attempt, aid)

    def add_experiment_note(self, eid, text, attempt_id=None, entry="typed", date=""):
        return self._xw(eid, repo.add_note, eid, text, attempt_id, entry, date)

    def edit_experiment_note(self, nid, version, text):
        self._xw(self._owner("experiment_notes", nid), repo.edit_note, nid, version, text)

    def delete_experiment_note(self, nid):
        self._xw(self._owner("experiment_notes", nid), repo.delete_note, nid)

    def report_progress(self, eid, kind, amount=None, total=None, text="", period=""):
        return self._xw(eid, repo.report, eid, kind, amount, total, text, period)

    def delete_report(self, pid):
        self._xw(self._owner("experiment_progress", pid), repo.delete_report, pid)

    # ------------------------------------------------------------------ the end
    def begin_reflection(self, eid):
        """Opens the reflection, or the one that was begun. Returns (finish, the question to show)."""
        f = self._xw(eid, repo.open_finish, eid)
        return f, self.reflection_question(eid)

    def reflection_question(self, eid):
        """The next local question, or "" when nothing more is asked: one to open, and at most one that follows a very short answer."""
        conn = self._xc(eid)
        f, plan = repo.finish_of(conn, eid), repo.plan_of(conn, eid)
        tried = rules.happened(repo.attempts_of(conn, eid))
        said = [t for t in (repo.turns_of(conn, f["id"]) if f else ()) if t["speaker"] == "user"]
        if not said:
            return OPENING if tried else UNTRIED
        if len(said) == 1 and tried and plan["prediction"] and len(said[0]["text"].split()) < 8:
            return f"You expected: “{plan['prediction']}” How does that look now?"
        return ""

    def keep_reflection_draft(self, eid, text):
        conn = self._xc(eid)
        f = repo.finish_of(conn, eid)
        if f and not f["closed_utc"]:
            with conn:
                repo.save_reflection_draft(conn, f["id"], text)

    def answer_reflection(self, eid, text):
        """Stores the question with the answer. Returns the next question or ""."""
        question = self.reflection_question(eid)

        def write(conn):
            f = repo.open_finish(conn, eid)
            if f["closed_utc"]:
                raise Conflict("The experiment is closed already. Correct an answer below, or reopen it.")
            if not (text or "").strip():
                raise ValueError("Your answer is missing")
            if question:
                repo.add_turn(conn, f["id"], "app", question)
            repo.add_turn(conn, f["id"], "user", text)
        self._xw(eid, write)
        return self.reflection_question(eid)

    def edit_reflection(self, eid, turn_id, text):
        self._xw(eid, repo.edit_turn, turn_id, text)

    def finish_experiment(self, eid, outcome="finished", reason=""):
        """Closes it on this computer. Nothing is sent and nothing else is needed."""
        return self._xw(eid, repo.close, eid, outcome, reason)

    def reopen_experiment(self, eid):
        self._cancel_experiment_jobs(eid)
        self._xw(eid, repo.reopen, eid)

    # ------------------------------------------------------------------ the summary
    def summary_block_reason(self, eid):
        return self.role_block_reason("sub", persistence="session_only" if self._xc(eid) is self.mem else "saved")

    def prepare_experiment_summary(self, eid, removed=()):
        """The exact request for the review. Nothing is sent. `removed`: keys of entries the user took out."""
        conn = self._xc(eid)
        f = repo.finish_of(conn, eid)
        if f is None or not f["closed_utc"]:
            raise ValueError("Finish the experiment first")
        reason = self.summary_block_reason(eid)
        if reason:
            raise ValueError(reason)
        x = self.experiment(eid)
        if not (x["attempts"] or x["notes"] or any(t["speaker"] == "user" for t in x["turns"])):
            raise ValueError("There is nothing to summarize yet. The experiment stays finished without a conclusion.")
        request = summaries.build(x["plan"]["question"], x["plans"], x["measures"], x["attempts"], x["notes"], x["turns"], removed)
        self.experiment_prepared = PreparedSummary(eid, f["id"], self._helper_destination(), request, tuple(removed), x["plan"]["question"])
        return self.experiment_prepared

    def without_experiment_entry(self, key):
        p = self.experiment_prepared
        entry = next((e for e in p.request.entries if e.key == key), None) if p else None
        if p is None or key != "counts" and (entry is None or not entry.removable):
            return p
        return self.prepare_experiment_summary(p.experiment_id, (*p.removed, key))

    def decline_experiment_summary(self):
        self.experiment_prepared = None

    def _summary_holds(self, conn, eid, fid, inputs):
        f = repo.finish_of(conn, eid)
        return f is not None and f["id"] == fid and bool(f["closed_utc"]) and repo.inputs_hold(conn, eid, inputs)

    def approve_experiment_summary(self):
        """Sends the request the user just saw, once. Returns the summary's ID."""
        p = self.experiment_prepared
        if p is None:
            raise ValueError("Nothing is waiting for review.")
        eid, conn = p.experiment_id, self._xc(p.experiment_id)
        if self.summary_block_reason(eid) or p.destination != self._helper_destination():
            raise ValueError("The sub-agent changed in Settings. Prepare the summary again.")
        if not self._summary_holds(conn, eid, p.finish_id, p.request.inputs()):
            self.experiment_prepared = None
            raise Conflict("An entry changed since this was shown. Nothing was sent. Prepare the summary again.")
        if any(j.experiment_id == eid for j in self.experiment_jobs.values()):
            raise ValueError("A summary is already being written.")
        self.experiment_prepared = None
        with conn:
            sid = repo.add_summary(conn, p.finish_id, "running", "agent", p.destination, p.request.text, p.request.inputs(), p.request.coverage)
        job = self.experiment_jobs[sid] = Job(sid, eid, p.finish_id, conn, request=p.request)
        d, text = dict(p.destination), p.request.text

        def mine():
            """Whether an answer may still be written: the same job, the same database, and nobody ended it."""
            if self.experiment_jobs.get(sid) is not job or job.conn not in (self.store, self.mem):
                return False
            s = repo.summary(job.conn, sid)
            return s is not None and s["status"] == "running"

        def over(status, **more):
            if mine():
                with job.conn:
                    repo.set_summary(job.conn, sid, status=status, **more)
            if self.experiment_jobs.get(sid) is job:
                del self.experiment_jobs[sid]
                self.listener(self._event("experiment_changed", data={"id": eid, "summary": sid}))

        def work(token):
            def started():
                job.sent = True
            return self._helper_send(d["provider"], d["effort"], summaries.SYSTEM, text, summaries.SCHEMA, token, False, TIMEOUT, started)

        def done(data):
            if not mine():
                return over("stale")
            if not self._summary_holds(job.conn, eid, job.finish_id, job.request.inputs()):
                return over("stale")
            try:
                result = summaries.check(data, job.request)
            except summaries.Refused:
                return over("failed")
            over("draft", result=result, text=summaries.draft_text(result))

        def failed(exc):
            over("unknown" if job.sent and getattr(exc, "code", "") in ("unknown", "timeout") else "failed")

        def cancelled():
            over("unknown" if job.sent else "cancelled")

        job.token = self.jobs.submit(work, done, failed, cancelled, lane="background")
        self.listener(self._event("experiment_changed", data={"id": eid, "summary": sid}))
        return sid

    def stop_experiment_summary(self, eid):
        for j in list(self.experiment_jobs.values()):
            if j.experiment_id == eid and j.token:
                j.token.cancel()

    def _cancel_experiment_jobs(self, eid=None):
        """Reopening, deletion, a restore or the end of the app: nothing under way may write any more."""
        if self.experiment_prepared and eid in (None, self.experiment_prepared.experiment_id):
            self.experiment_prepared = None
        for sid, j in list(self.experiment_jobs.items()):
            if eid in (None, j.experiment_id):
                del self.experiment_jobs[sid]
                if j.token:
                    j.token.cancel()
                if j.conn in (self.store, self.mem) and repo.summary(j.conn, sid):
                    with j.conn:
                        repo.set_summary(j.conn, sid, status="unknown" if j.sent else "cancelled")

    def write_experiment_summary(self, eid, text):
        """The user's own words, without any agent."""
        def write(conn):
            f = repo.finish_of(conn, eid)
            if f is None or not f["closed_utc"]:
                raise ValueError("Finish the experiment first")
            sid = repo.add_summary(conn, f["id"], "draft", "user", inputs=repo.versions(conn, eid))
            repo.publish_summary(conn, sid, text)
            return sid
        return self._xw(eid, write)

    def save_experiment_summary(self, eid, sid, text, version=None):
        """The draft or the saved one, as the user corrected it. Every use of the wording before ends."""
        def write(conn):
            s = repo.summary(conn, sid)
            if s and s["status"] == "draft" and not repo.inputs_hold(conn, eid, s["inputs"]):
                repo.set_summary(conn, sid, inputs_json=json.dumps(repo.versions(conn, eid)))       # the user read it beside the entries as they are
            repo.publish_summary(conn, sid, text, version)
        self._xw(eid, write)

    def undo_experiment_summary(self, eid, sid):
        self._xw(eid, repo.withdraw_summary, sid)

    # ------------------------------------------------------------------ chains
    def chains(self):
        """The questions with what a row shows, active ones first."""
        rows, out = [e for e in self.experiments() if not e["temporary"]], []
        for c in repo.chains(self.store):
            members = [e for e in rows if e["chain_id"] == c["id"]]
            active = [e for e in members if e["state"] == "active" and not e["archived_utc"]]
            out.append({**c, "members": members, "active": len(active), "open": sum(e["state"] in ("active", "paused", "draft") for e in members),
                        "archived": bool(members) and all(e["archived_utc"] for e in members), "changed": max([c["updated_utc"], *(e["updated_utc"] for e in members)])})
        out.sort(key=lambda c: c["changed"], reverse=True)
        return sorted(out, key=lambda c: (c["archived"], not c["active"], c["status"] != "open"))

    def chain(self, cid):
        return next((c for c in self.chains() if c["id"] == cid), None)

    def _stored(self, *eids):
        if any(self._xc(e) is self.mem for e in eids):
            raise ValueError("Save this experiment to this device first")

    def branch_experiment(self, parent, plan, measures, how, title="", changed="", reason="", uncertainty=""):
        self._stored(parent)
        return self._xw(parent, repo.branch_from, parent, plan, measures, how, title, changed, reason, uncertainty)

    def relate_experiments(self, a, b, reason=""):
        self._stored(a, b)
        self._xw(a, repo.relate, a, b, reason)

    def unrelate_experiments(self, eid, link_id):
        self._xw(eid, repo.unrelate, link_id)

    def branch_versions(self, eid):
        return repo.branch_versions(self.store, eid)

    def move_experiment(self, eid, parent, expected=None):
        self._stored(eid, parent)
        return self._xw(eid, repo.move, eid, parent, expected)

    def detach_experiment(self, eid, expected=None):
        return self._xw(eid, repo.detach, eid, expected)

    def group_experiment(self, eid, chain_id="", question="", expected=None):
        """Under an existing question, or with `question` under a new one of its own."""
        self._stored(eid)
        return self._xw(eid, repo.into_chain, eid, chain_id, expected) if chain_id else self._xw(eid, repo.split_chain, eid, question, expected)

    def merge_chains(self, keep, other):
        return self._xw("", repo.merge_chains, keep, other)

    def archive_experiment(self, eid, on=True, expected=None):
        return self._xw(eid, repo.archive, eid, on, expected)

    def last_move(self):
        return repo.last_move(self.store)

    def undo_move(self, mid):
        self._xw("", repo.undo_move, mid)

    def set_chain(self, cid, rev, **changes):
        self._xw("", repo.set_chain, cid, rev, **changes)

    def compare_experiments(self, a, b):
        """Two experiments side by side: what changed, and what can be compared because it was noted on the same scale."""
        x, y = self.experiment(a), self.experiment(b)
        rows = [[{r["label"]: r for r in rules.comparisons(e["measures"], e["attempts"])}, {rules.scale(m) for m in e["measures"]}, e] for e in (x, y)]
        both = {s[1] for s in rows[0][1] & rows[1][1]}                      # casefolded labels on one scale
        changed = [(name, x["plan"][k] or "—", y["plan"][k] or "—") for k, name in (("activity", "Activity"), ("cue", "When"), ("comparison", "Compared"), ("effort", "Effort")) if x["plan"][k] != y["plan"][k]]
        return {"left": x, "right": y, "changed": changed, "links": [k for k in x["links"] if {k["from_id"], k["to_id"]} == {a, b}],
                "same": sorted(label for label in rows[0][0] if label.casefold() in both), "not_comparable": sorted({l for r in rows for l in r[0] if l.casefold() not in both})}

    # ------------------------------------------------------------------ discoveries
    def discoveries(self):
        return repo.discoveries(self.store)

    def discovery_history(self, did):
        return repo.discovery_history(self.store, did)

    def keep_discovery(self, data, links):
        self._stored(*(x[0] for x in links))
        return self._xw(links[0][0] if links else "", repo.keep_discovery, data, links)

    def change_discovery(self, did, rev, data=None, kind="correction", status=None, links=None):
        return self._xw("", repo.change_discovery, did, rev, data, kind, status, links)

    def delete_discovery(self, did):
        self._xw("", repo.delete_discovery, did)

    def excerpt_text(self, kind, item_id):
        return repo.excerpt_text(self.store, kind, item_id)

    def use_in_chats(self, kind, item_id, text, context_ids):
        return self._xw("", repo.allow_use, kind, item_id, text, context_ids)

    def stop_in_chats(self, kind, item_id):
        self._xw("", repo.stop_use, kind, item_id)

    def save_discovery_to_history(self, did, rev, context_ids, category="strategy"):
        """Into the Personal Model, as a longer-lived note with where it comes from. A conclusion is no occasion, so no pattern can rest on it."""
        def write(conn):
            d = repo.discovery(conn, did)
            if d is None or d["rev"] != rev or not repo.discovery_current(conn, did) or d["status"] != "kept":
                raise Conflict("Something it rests on changed. Review the discovery first.")
            if d["observation_id"]:
                raise ValueError("It is saved there already")
            if not context_ids:
                raise ValueError("Choose at least one section")
            when = " to ".join(personal_repo.date_label(x) for x in dict.fromkeys((d["date_from"], d["date_to"])) if x)
            parts = [d["text"], f"Applies to: {d['scope']}" if d["scope"] else "", f"Still open: {d['uncertainty']}" if d["uncertainty"] else "",
                     "From my experiment " + ", ".join(f"“{x['title']}”" for x in d["links"]) + (f" ({when})" if when else "")]
            item = personal_repo.insert_item(conn, category, d["topic"] or d["text"][:120], context_ids, "\n".join(p for p in parts if p))
            version = personal_repo.item(conn, item)["version"]
            conn.execute("UPDATE experiment_discoveries SET observation_id = ? WHERE id = ?", (f"{item}@{version}", did))
            return item
        return self._xw("", write)

    def proposed_observation(self, aid):
        """The exact note an occasion would become for Patterns: {"text", "date", "existing"}."""
        eid = self._owner("experiment_attempts", aid)
        self._stored(eid)
        a = repo.attempt(self.store, aid)
        known = next((s["source_id"] for s in a["sources"] if s["kind"] == "observation" and personal_repo.observation(self.store, s["source_id"])), "")
        text = "; ".join(x.rstrip(".") for x in (a["outcome"], *(n["text"] for n in a["notes"]), a["circumstances"]) if x)
        return {"text": text[:personal_repo.TEXT_CHARS], "date": a["date"], "existing": known}

    def publish_attempt(self, aid, version, text, context_ids, pattern_id="", occurred="yes"):
        """The user approved this note about one occasion. It is one occasion for a pattern, whatever else tells of it."""
        eid = self._owner("experiment_attempts", aid)
        self._stored(eid)

        def write(conn):
            a = repo.attempt(conn, aid)
            if a["version"] != version:
                raise Conflict("This occasion changed since you opened it.")
            if a["status"] not in ("tried", "partly") or a["maybe_same_as"]:
                raise ValueError("Only something that happened, and is told once, can be a note about you")
            old = next((s["source_id"] for s in a["sources"] if s["kind"] == "observation" and (personal_repo.observation(conn, s["source_id"]) or {}).get("status") in ledger.USABLE), "")
            if old:
                return old
            oid = personal_repo.insert_observation(conn, context_ids, text, a["date"], note="from an experiment")
            repo.add_source(conn, eid, "observation", oid, personal_repo.observation(conn, oid)["version"], role="published", attempt_id=aid)
            return oid
        oid = self._xw(eid, write)
        if pattern_id:
            spec = pattern_repo.load(self.store, pattern_id)
            if not any(e["id"] == oid for c in spec["cases"] for e in c["evidence"]):
                self.add_case(pattern_id, pattern_repo.get(self.store, pattern_id)["current_rev"], oid, occurred)
        return oid

    def link_attempt_note(self, aid, observation_id):
        """A note that is already in a section tells of the same occasion."""
        eid = self._owner("experiment_attempts", aid)
        self._stored(eid)

        def write(conn):
            o = personal_repo.observation(conn, observation_id)
            if o is None or o["status"] not in ledger.USABLE:
                raise Conflict("This note no longer exists")
            if conn.execute("SELECT 1 FROM experiment_sources WHERE attempt_id = ? AND kind = 'observation'", (aid,)).fetchone():
                raise ValueError("This occasion is linked to a note already")
            repo.add_source(conn, eid, "observation", observation_id, o["version"], role="told", attempt_id=aid)
            repo.settle(conn)
        self._xw(eid, write)

    # ------------------------------------------------------------------ from a chat
    def attach_to_experiment(self, eid, session_id, turn_id, text, how="note", status="tried", date="", attempt_id=None, maybe="", entry="chat"):
        """What the user picked from a message, after they saw where it goes. `how`: "note", or "attempt" for a new occasion. The same pick sent twice is stored once."""
        conn, there = self._xc(eid), self.conn_for(session_id)
        if conn is self.store and there is self.mem:
            source = []                                                     # a saved record never points at an unsaved chat
        else:
            source = [{"kind": "turn", "id": turn_id, "role": "told"}]
        key = "chat:" + hashlib.sha256(f"{turn_id}|{text.strip()}".encode()).hexdigest()[:24]
        if how == "attempt":
            return self._xw(eid, repo.record, eid, {"status": status, "date": date, "outcome": text, "entry": entry, "maybe": maybe}, None, source, key)
        old = conn.execute("SELECT n.id FROM experiment_notes n JOIN experiment_sources s ON s.note_id = n.id WHERE n.experiment_id = ? AND s.source_id = ? AND n.text = ?",
                           (eid, turn_id, text.strip())).fetchone()
        return old[0] if old else self._xw(eid, repo.add_note, eid, text, attempt_id, entry, date, source)

    # ------------------------------------------------------------------ cards in a chat
    def experiment_cards(self, session_id=None):
        """The cards of one conversation, for its transcript. Decided ones stay as one line."""
        sid = session_id or self.current.id
        if not sid:
            return []
        out = []
        for o in repo.offers(self.conn_for(sid), sid):
            if o["source_kind"] == "practice":
                continue
            if o["state"] == "shown" and (o["expires_utc"] <= db.utc_now() or not self._offer_holds(o)):
                o["state"] = "expired"
            out.append(o)
        return out

    def suggested_experiments(self):
        """What the page lists under Suggested: the one open invitation and what the user kept for later."""
        return [o for conn in (self.mem, self.store) for o in repo.offers(conn, states=("shown", "saved")) if o["source_kind"] not in ("visit", "practice") and o["payload"]
                and (o["state"] == "saved" or o["expires_utc"] > db.utc_now()) and self._offer_holds(o)]

    def _offer_conn(self, oid):
        return self.mem if repo.offer(self.mem, oid) else self.store

    def _offer_holds(self, o):
        """Whether its source still says what it said when the card came up. One the user wrote or saved themself needs none."""
        if o["source_kind"] != "pattern":
            return True
        p = pattern_repo.get(self.store, o["source_id"])
        return p is not None and p["current_rev"] == o["source_rev"] and p["verdict"] in ("agree", "partly") and p["lifecycle"] != "retired"

    def accept_offer(self, oid, payload=None, accept=True):
        """The plan of the card, or as the user changed it. Two answers at once make one experiment. Returns its ID."""
        conn = self._offer_conn(oid)
        o = repo.offer(conn, oid)
        if o is None:
            raise Conflict("This suggestion no longer exists")
        if o["source_kind"] == "practice":
            raise Conflict("This suggestion is no longer open")
        if o["experiment_id"]:
            return o["experiment_id"]
        if o["state"] not in ("shown", "saved") or o["state"] == "shown" and o["expires_utc"] <= db.utc_now() or not self._offer_holds(o):
            raise Conflict("This suggestion is no longer open")
        p = payload or o["payload"]
        with conn:
            eid = repo.create(conn, p["plan"], p.get("measures") or (), p.get("title", ""), "pattern" if o["source_kind"] == "pattern" else "chat", p.get("sources") or ())
            if not repo.decide_offer(conn, oid, "accepted", eid):
                raise Conflict("This suggestion is no longer open")
            if accept:
                repo.accept(conn, eid, repo.get(conn, eid)["version"], f"offer:{oid}")
        self.listener(self._event("experiment_changed", o["session_id"], {"id": eid, "offer": oid}))
        return eid

    def decide_offer(self, oid, state):
        """saved, dismissed, rejected or never."""
        conn = self._offer_conn(oid)
        with conn:
            repo.decide_offer(conn, oid, state)
        self.listener(self._event("experiment_changed", self.current.id, {"id": "", "offer": oid}))

    def take_offer_answer(self, text):
        """A typed yes or no that can only mean the one open card under the latest answer. Returns {"answer", "id"} or None; then the message is an ordinary one."""
        answer, sid = rules.clear_answer(text), self.current.id
        if not answer or not sid:
            return None
        conn = self.conn_for(sid)
        turns = srepo.list_turns(conn, sid)
        cards = [o for o in self.experiment_cards(sid) if o["state"] == "shown"]
        last = turns[-1] if turns else None
        if not last or last["role"] != "assistant" or len(cards) != 1 or cards[0]["turn_id"] != last["id"] or cards[0]["source_kind"] == "visit" or "?" in last["text"]:
            return None                                                     # the answer asked something itself, so the yes may be for that
        if conn.execute("SELECT 1 FROM chat_proposals WHERE session_id = ? AND status = 'pending'", (sid,)).fetchone():
            return None
        eid = ""
        if answer == "yes":
            eid = self.accept_offer(cards[0]["id"])
        else:
            self.decide_offer(cards[0]["id"], "rejected")
        self.write_journal(text)
        return {"answer": answer, "id": eid}

    def _after_reply(self, sid, tid, reply_id, message, data, app, cards):
        """Once an answer is stored: the one decision it may carry, else perhaps one invitation from this computer. A failure here never touches the answer."""
        if app.get("origin") != "pc" or app.get("mode") == "yapping" or cards or safety.danger_cue(message) or safety.medical_request(message):
            return
        try:
            version = app.get("workflow")
            decision = workflows.read(data, version) if version in workflows.SCHEMAS else None
            if decision:
                self._decided(sid, reply_id, message, decision)
            elif not version or workflows.empty(data):
                self._perhaps_invite(sid, tid, reply_id, message)
        except (Conflict, ValueError, KeyError):
            pass

    def _decided(self, sid, reply_id, message, d):
        if rules.wants_quiet(message):
            return
        if d["workflow"] == "second_take":
            self.consider_practice_offer(sid, reply_id, message, d)
            return
        conn = self.conn_for(sid)
        if d["workflow"] == "pattern_detective":
            if pattern_rules._ASKS_FOR_IT.search(message) or workflows.asks(message):
                with conn:
                    repo.add_offer(conn, {"page": "patterns", "question": d["question"]}, {"marks": rules.marks(d["question"]), "source": "visit:patterns"}, sid, reply_id)
            return
        plan = {"format": "one", "question": d["question"], "activity": d["activity"], "effort": d["effort"], "prediction": d["prediction"]}
        payload, idea = {"plan": plan, "why": d["why"], "measures": [], "title": "", "sources": []}, {"marks": rules.marks(f"{d['question']} {d['activity']}"), "source": "", "keys": ()}
        if workflows.asks(message):                                         # the user asked: it isn't an invitation and spends nothing
            with conn:
                repo.add_offer(conn, payload, idea, sid, reply_id)
        else:
            self._invite(sid, reply_id, payload, idea)

    def _perhaps_invite(self, sid, tid, reply_id, message):
        """Looks for a reviewed pattern that fits this message and has something the user wanted to try. No model and no request."""
        if self.pref("experiment_offers") != "1" or self.current.id != sid or not self.automatic() or not self.patterns_here():
            return
        topics = [r[0] for r in self.conn_for(sid).execute("SELECT context_id FROM turn_topics WHERE turn_id = ? AND state = 'matched'", (tid,))]
        found = pattern_repo.lookup(self.store, message, topics, self.who_is_meant(message).eligible, (), (self.session_consent().get("patterns") or {}).get("off", ()), 10_000, (1, 10_000))
        if not found:
            return
        spec, p = pattern_repo.load(self.store, found[0].pattern_id), pattern_repo.get(self.store, found[0].pattern_id)
        counts = pattern_rules.counts(spec)
        plan = next((t for t in reversed(spec["tries"]) if t["attempted"] == "suggested" and not workflows.unsafe(t["strategy"])), None)
        if plan is None or not pattern_rules.enough(counts) or pattern_rules.standing(spec, p["review_days"], clock.today()) != "current":
            return
        payload = {**self.experiment_prefill("pattern", p["id"], plan["strategy"]), "title": "",
                   "why": f"It fits your pattern “{spec['title']}”: {rules.plural(counts['occurred'], 'occasion')} in {rules.plural(counts['sessions'], 'session')}. You wrote this down as something to try."}
        self._invite(sid, reply_id, payload, {"marks": rules.marks(f"{payload['plan']['question']} {plan['strategy']}"), "source": f"pattern:{p['id']}",
                                              "keys": [c["key"] for c in spec["cases"] if c["occurred"] == "yes"]}, p["current_rev"])

    def _invite(self, sid, reply_id, payload, idea, source_rev=None):
        """Shows an unsolicited card if nothing at all speaks against it. The check and the claim are one step, so of two at once one wins."""
        now, session = clock.now(), self.session(sid)
        if self.practice or self.pref("experiment_offers") != "1" or session["persistence"] != "saved" or session["mode"] == "yapping" or session["state"] != "open" or sid in self.processing:
            return
        said = [t["text"] for t in srepo.list_turns(self.store, sid) if t["role"] != "assistant"][-3:]
        if any(rules.wants_quiet(t) or safety.danger_cue(t) for t in said) or any(recall.is_closing(t) for t in said[-1:]) or rules.in_quiet_hours(now, self.pref("quiet_hours")):
            return
        if self.store.execute("SELECT 1 FROM experiment_finishes f JOIN experiments e ON e.id = f.experiment_id WHERE f.closed_utc IS NULL AND f.reopened_utc IS NULL").fetchone():
            return
        with self.store:
            self.store.execute("BEGIN IMMEDIATE")
            if not self.proactive_attention_available(sid):
                return
            repo.expire_offers(self.store)
            finishes = [r[0] for r in self.store.execute("SELECT closed_utc FROM experiment_finishes WHERE closed_utc IS NOT NULL")]
            offers = [o for o in repo.offers(self.store) if o["source_kind"] != "visit"]
            if rules.held(idea, now, sid, displays=repo.displays(self.store), completed=repo.completed_sessions(self.store), experiments=repo.ideas(self.store), offers=offers, finishes=finishes):
                return
            oid = repo.add_offer(self.store, payload, idea, sid, reply_id, True, source_rev)
            repo.count_display(self.store, oid, "life_experiment", sid)

    # ------------------------------------------------------------------ in the next message
    def experiments_here(self):
        return self.pref("experiment_chat") == "1"

    def _working(self, text, elig, sections, delivered, used_tokens):
        """At most one approved text that fits, and what the user brought back from a page for this conversation."""
        out = Working(results=tuple(r for r in self.visit_results if r.belongs_to(self.current)))
        out.sections = [(f"result:{r.id}", f"what the user brought back from another page of the app: {r.title}", r.text, f"result:{r.id}") for r in out.results]
        if elig is None or not self.experiments_here():
            return out
        room = self.recall_budget().evidence_tokens - used_tokens - WRAPPER_TOKENS
        try:
            found = repo.lookup(self.store, text, [c["id"] for c in sections], elig, delivered, (self.session_consent().get("experiments") or {}).get("off", ()), room)
        except Exception:  # noqa: BLE001 - background is optional; the message goes on without it
            found = None
        if found:
            out.uses = (found.id,)
            out.sections.append((f"experiment:{found.id}", "a result from an experiment the user did on themself, in the words they approved. It may or may not fit this message: use it "
                                 "only if it helps, as a question or something to compare with, never as advice, a cause or proof", found.text, found.ref))
        return out

    def _working_holds(self, p):
        """Right before sending: whether each of them may still be used exactly as it is."""
        w = p.working
        if w is None:
            return True
        elig = self.who_is_meant(p.text).eligible if w.uses else None
        return all(r in self.visit_results and self._result_holds(r) for r in w.results) and (not w.uses or self.experiments_here() and all(repo.still_usable(self.store, u, elig) for u in w.uses))

    def drop_experiment_here(self, use_id):
        """The user took it out of a message, so it stays out of this session."""
        r = self.store.execute("SELECT item_id FROM experiment_uses WHERE id = ?", (use_id,)).fetchone()
        if r:
            consent = self.session_consent()
            old = consent.get("experiments") or {}
            consent["experiments"] = {**old, "off": sorted({*old.get("off", []), r[0]})}
            self._save_consent(consent)

    def experiment_of_use(self, use_id):
        """For “View experiment”: which one a text in a request came from, or None when it is gone."""
        r = self.store.execute("SELECT experiment_id FROM experiment_uses WHERE id = ?", (use_id,)).fetchone()
        return r[0] if r else None

    # ------------------------------------------------------------------ a page opened from a conversation, and back
    def begin_visit(self, page):
        self.visit = workflows.Visit(page, self.current, self.visit)
        return self.visit

    def end_visit(self, title="", text="", checks=None):
        """Leaves the page. With a text, that conversation gets it once, as something the user can still take out. Returns the visit it goes back to first, or None."""
        v, self.visit = self.visit, self.visit.parent if self.visit else None
        if v and text.strip() and self._origin_exists(v.origin):
            r = workflows.Result(db.new_id(), title, " ".join(text.split())[:1200], v.origin, checks or {})
            if self._result_holds(r):
                self.visit_results.append(r)
                self.listener(self._event("visit_result", v.origin.id, {"id": r.id}))
        return self.visit

    def _origin_exists(self, origin):
        return origin is self.current or bool(origin.id) and srepo.get_session(self.conn_for(origin.id), origin.id) is not None

    def _result_holds(self, r):
        c = r.checks
        if "pattern" in c and (pattern_repo.get(self.store, c["pattern"]) or {}).get("current_rev") != c["rev"]:
            return False
        if "experiment" in c:
            conn = self._xc(c["experiment"])
            return repo.holds(conn, c["deps"])
        return True

    def experiment_checks(self, eid):
        return {"experiment": eid, "deps": repo.deps_of(self._xc(eid), [(eid, "")])}

    def results_here(self):
        """What waits for the next message of this conversation. One whose source changed is gone."""
        self.visit_results = [r for r in self.visit_results if self._origin_exists(r.origin) and self._result_holds(r)]
        return [r for r in self.visit_results if r.belongs_to(self.current)]

    def drop_result(self, rid):
        self.visit_results = [r for r in self.visit_results if r.id != rid]

    # ------------------------------------------------------------------ the rest of the app
    def _forget_experiment_session(self, session_id):
        """Before a chat is deleted."""
        conn = self.conn_for(session_id)
        turns = [r[0] for r in conn.execute("SELECT id FROM turns WHERE session_id = ?", (session_id,))]
        with conn:
            repo.forget_session(conn, session_id, turns)
        self.visit_results = [r for r in self.visit_results if r.origin.id != session_id]
        if self.visit and self.visit.origin.id == session_id:
            self.visit = None

    def _drop_experiment_work(self):
        self._cancel_experiment_jobs()
        self.visit, self.visit_results = None, []
