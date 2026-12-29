"""Controller part: End session, from pausing the transcript to the commit.

1. Freeze: `end_session` pauses the session. `start_draft` takes the turns since the last commit and prepares the exact
   requests for the sub-agent (`app/session_extract.py`). Nothing is sent: a session_review event asks the user.
2. `approve_processing` runs the jobs the user allowed, side by side on the background lane. A job that fails doesn't
   lose the others: `retry_processing` runs only the failed ones again, `finish_processing` goes on with what is there.
3. The answers are checked and compared with earlier entries on this computer. When a new entry resembles an earlier one,
   or a section could get a new overview, that second request contains earlier records, so it is reviewed again.
4. The commit is written (`app/session_commit.py`). A session-only chat waits for `save_pending_commit`.

At every point the user can stop, return to the chat, write the summary themself or end without one. Results that arrive
after that, or for an earlier revision, are dropped. The state lives in memory: after a restart an ended session is
simply prepared again. Closing a Yapping session does none of this.
"""
import json
from dataclasses import dataclass, field

from app import clock, contexts_repo, corrections, events, goals_repo, personal_repo, session_commit
from app import session_extract as ex
from app import sessions_repo as srepo
from app import validation
from app.agents import HelperJob

TIMEOUT = 300


@dataclass
class Processing:
    """One ended session on its way to a commit. `state`: review, blocked (no sub-agent), running, stopped, partial,
    review_more, unsaved (the write failed)."""
    sid: str
    revision: int
    frozen: ex.Frozen
    draft: session_commit.Draft
    destination: dict = field(default_factory=dict)
    jobs: list = field(default_factory=list)       # the first round, exactly as reviewed
    more: list = field(default_factory=list)       # the second round
    labels: dict = field(default_factory=dict)     # second round: purpose -> labels
    state: str = "review"
    compare: bool = True
    allowed: set = field(default_factory=set)
    results: dict = field(default_factory=dict)
    failed: dict = field(default_factory=dict)     # purpose -> error code; "rejected": nothing of the answer passed the checks
    token: object = None


class SessionMixin:
    # ------------------------------------------------------------------ 1. freeze and prepare
    def end_session(self, final_journal_text=""):
        """Pauses the transcript and prepares what the sub-agent would read. Returns the revision."""
        if self.pending is not None or self.preparing is not None:
            raise RuntimeError("settle the current reply first")
        if final_journal_text.strip():
            self.write_journal(final_journal_text)
        sid = self.current.id
        if sid is None:
            raise ValueError("nothing to end")
        conn = self.conn_for(sid)
        srepo.set_draft(conn, sid, "")
        if srepo.get_session(conn, sid).get("mode") == "yapping":
            # Closing a yapping session writes nothing: no summary, no commit, no call.
            srepo.set_state(conn, sid, "reviewed")
            return srepo.bump_revision(conn, sid)
        srepo.set_state(conn, sid, "ended")
        revision = srepo.bump_revision(conn, sid)
        self.start_draft(sid, revision)
        return revision

    @property
    def review_job(self):
        """The token of a running End session, or None."""
        return next((p.token for p in self.processing.values() if p.token is not None), None)

    def processing_for(self, sid):
        """The End session under way for this session, or None."""
        p = self.processing.get(sid)
        return p if p and self._still_ended(p) else None

    def _still_ended(self, p):
        s = self.session(p.sid)
        return bool(s) and s["state"] == "ended" and s["revision"] == p.revision

    def _new_turns(self, sid):
        """The turns after the last commit that belong to the conversation, and the feeling chosen before them."""
        since = self.session(sid)["committed_seq"]
        turns, before = [], None
        for t in srepo.list_turns(self.conn_for(sid), sid):
            feeling = json.loads(t["settings_json"] or "{}").get("feeling")
            if t["seq"] <= since:
                before = feeling if t["role"] != "assistant" else before
            elif t["role"] != "assistant" or t["delivery"] == "reply":
                turns.append({**t, "feeling": feeling})
        return turns, before

    def start_draft(self, sid, revision, sections=None):
        """Prepares End session for review. Emits session_review, or review_failed with the code no_agent when no
        sub-agent can be used here. A session with nothing new is committed at once.

        Only the sections selected in the session take part, with the goals linked to them. When none is selected, none
        is: the summary is still offered, without any section or goal. `sections`: the IDs the user chose for this
        ending instead (`choose_sections`)."""
        self._drop_processing(sid)
        turns, before = self._new_turns(sid)
        draft = session_commit.Draft()
        if not turns:
            self._draft_ready(sid, revision, draft)
            return
        s = self.session(sid)
        contexts = contexts_repo.get_many(self.store, json.loads(s.get("context_ids") or "[]")
                                          if sections is None else list(sections))
        goals = self.goal_details(goals_repo.goals_for_contexts(self.store, [c["id"] for c in contexts]), notes=0)
        chosen = {c["id"] for c in contexts}
        frozen = ex.freeze(turns, contexts, goals, [c["name"] for c in contexts_repo.list_contexts(self.store) if c["id"] not in chosen])
        feelings = {t["id"]: t["feeling"] for t in turns}
        for t in frozen.turns:
            t["feeling"] = feelings[t["id"]]
        draft.omitted_turns = frozen.omitted
        if self.pref("mental_record") == "1":
            draft.feelings = ex.chosen_feelings(frozen.turns, before)
        p = self.processing[sid] = Processing(sid, revision, frozen, draft)
        reason = self.role_block_reason("sub", persistence=s["persistence"])
        if reason:
            p.state = "blocked"
            self.listener(self._event("review_failed", sid, {"revision": revision, "code": "no_agent",
                                                             "message": reason}))
            return
        p.destination = self._helper_destination()
        p.jobs = [HelperJob("summary", ex.SUMMARY_SYSTEM, ex.summary_request(frozen), ex.summary_schema(frozen), {})]
        if contexts:
            p.jobs.append(HelperJob("observations", ex.OBSERVE_SYSTEM, ex.observe_request(frozen), ex.observe_schema(frozen), {}))
        if self.pref("mental_helper") == "1" and ex.feeling_turns(frozen):
            p.jobs.append(HelperJob("feelings", ex.FEELINGS_SYSTEM, ex.feelings_request(frozen), ex.feelings_schema(frozen), {}))
        self.listener(self._event("session_review", sid, {"revision": revision}))

    def choose_sections(self, sid, context_ids):
        """The user picks the sections End session may add to, on the review of a session that has none selected.
        Prepares the review again; nothing is sent, and the session's own selection stays as it is."""
        p = self.processing_for(sid)
        if p is None or p.state != "review":
            raise ValueError("Nothing is waiting for review.")
        if self.session(sid)["revision"] != p.revision:
            raise ValueError("The session changed. Prepare the review again.")
        self.start_draft(sid, p.revision, list(dict.fromkeys(context_ids)))

    # ------------------------------------------------------------------ 2. the first round
    def approve_processing(self, sid, purposes, compare=True):
        """Runs the reviewed jobs the user left on. `compare`: also prepare the second round, which is reviewed again
        before anything of it is sent."""
        p = self.processing_for(sid)
        if p is None or p.state != "review":
            raise ValueError("Nothing is waiting for review.")
        purposes = {j.purpose for j in p.jobs} & set(purposes)
        if not purposes:
            raise ValueError("Choose at least one job, or write the summary yourself.")
        if p.destination != self._helper_destination():
            raise ValueError("The sub-agent changed in Settings. Prepare the review again.")
        p.allowed, p.compare = purposes, compare
        self._run_round(p, [j for j in p.jobs if j.purpose in purposes])

    def retry_processing(self, sid):
        """Runs only the failed jobs again, with the same text the user approved."""
        p = self.processing_for(sid)
        if p is None or p.state != "partial":
            raise ValueError("There is nothing to retry.")
        if p.destination != self._helper_destination():
            raise ValueError("The sub-agent changed in Settings. Prepare the review again.")
        self._run_round(p, [j for j in p.jobs if j.purpose in p.failed])

    def finish_processing(self, sid):
        """Goes on without the jobs that failed. The record says what is missing."""
        p = self.processing_for(sid)
        if p is None or p.state != "partial" or not p.results:
            raise ValueError("There is nothing to finish.")
        self._second_round(p)

    def _read_first(self, frozen):
        parse = {"summary": ex.parse_summary, "observations": ex.parse_observations, "feelings": ex.parse_feelings}
        return lambda job, data: parse[job.purpose](data, frozen)

    def _run_round(self, p, jobs):
        p.state, p.failed = "running", {}

        def done(results, failed):
            for purpose, found in results.items():
                checks = p.draft.checks[purpose] = found["checks"] if purpose == "summary" else found[1]
                if purpose != "summary" and checks.nothing_left:    # an answer of which nothing is usable is no success
                    failed[purpose] = "rejected"
                else:
                    p.results[purpose] = found
            p.failed = failed
            if not failed:
                self._second_round(p)
                return
            p.state = "partial"
            code = "partial" if p.results else next(iter(failed.values()))
            self.listener(self._event("review_failed", p.sid, {"revision": p.revision, "code": code}))

        self._start(p, jobs, self._read_first(p.frozen), done)

    def _start(self, p, jobs, read, then):
        """Runs the jobs on the background lane; `then(results, failed)` follows on the UI thread unless the session was
        returned to the chat, ended another way or deleted meanwhile."""
        calls = self._log_calls(p.sid, jobs, p.destination)

        def current():
            p.token = None
            return self.processing.get(p.sid) is p and self._still_ended(p)

        def done(out):
            if current():
                then(*out)

        def failed(exc):
            if current():
                then({}, {j.purpose: "failed" for j in jobs})

        def cancelled():
            if current() and p.more:                        # the first answers stay; ask again about the second round
                p.state = "review_more"
                self.listener(self._event("session_review", p.sid, {"revision": p.revision}))
            elif current():
                p.state = "stopped"
                self.listener(self._event("review_failed", p.sid, {"revision": p.revision, "code": "stopped"}))

        p.token = self.jobs.submit(
            lambda token: self._run_jobs(p.sid, jobs, calls, p.destination, read, token, False, TIMEOUT),
            done, failed, cancelled, lane="background")

    # ------------------------------------------------------------------ 3. compare on this computer, then ask again
    def _collect(self, p):
        """Moves the checked answers into the draft."""
        d = p.draft
        d.jobs = {j.purpose: "done" if j.purpose in p.results else "failed" if j.purpose in p.failed else "skipped"
                  for j in p.jobs}
        if "summary" in p.results:
            found = p.results["summary"]
            d.summary, d.goals, d.log = found["summary"], found["goals"], found["log"]
            texts = [t["text"] for t in p.frozen.turns if t["role"] != "assistant"]
            session_commit.add_reported_milestones(d, texts, p.frozen.goals)
        for purpose, target in (("observations", "observations"), ("feelings", "feelings")):
            if purpose in p.results:
                getattr(d, target).extend(p.results[purpose][0])

    def _second_round(self, p):
        self._collect(p)
        d = p.draft
        existing = personal_repo.observations_in(self.store, {c for o in d.observations for c in o["context_ids"]})
        self._drop_corrected(d, p.frozen)
        self._drop_repeats(d, existing)
        if p.compare and d.observations:
            self._prepare_compare(p, existing)
            self._prepare_overviews(p)
        if not p.more:
            self._finish(p)
            return
        p.state = "review_more"
        self.listener(self._event("session_review", p.sid, {"revision": p.revision}))

    @staticmethod
    def _drop_corrected(d, frozen):
        """What the user told and then corrected in the same conversation: only the right version is kept."""
        order = {t["id"]: t["seq"] for t in frozen.turns}
        place = lambda x, side: (order.get(x["turn_id"], 0), x[side])  # noqa: E731
        for o in [o for o in d.observations if o.get("mend") and o["mend"].wrong]:
            before = [{**x, "id": x["key"], "event_date": x["date"]} for x in d.observations
                      if x is not o and not x.get("mend") and place(x, "end") <= place(o, "start")]
            ranked = corrections.rank(o, before)
            wrong = corrections.meant(ranked) if ranked else []
            if len(wrong) == 1:
                d.observations = [x for x in d.observations if x["key"] != wrong[0]]
                checks = d.checks.setdefault("observations", validation.Outcome(1, 1))
                checks.accepted -= 1
                checks.reject(validation.CORRECTED_LATER)

    def _drop_repeats(self, d, existing):
        """Exact repeats, found without a model: another source for the same entry, or nothing at all when the user had
        disagreed with it, archived it or corrected that very wording. The user's own explicit correction isn't held back by
        that: they may change their mind about what was right."""
        kept = []
        for o in d.observations:
            text, refused = ex.normal(o["text"]), False
            for e in existing:
                if not set(e["context_ids"]) & set(o["context_ids"]):
                    continue
                same = ex.normal(e["text"]) == text or events.repeats(o, e)
                if o.get("mend"):                           # the same words about another day are the correction itself
                    if same and e["status"] in ("confirmed", "tentative") and (o["date"] or "") == (e["event_date"] or "") and "with" not in o:
                        o.update(action="same", **{"with": {"id": e["id"], "version": e["version"]}})
                    continue
                if same and e["status"] in ("disputed", "archived") or e["version"] > 1 and any(
                        ex.normal(w) == text for w in personal_repo.corrected_wordings(self.store, e["id"])):
                    refused = True
                    break
                if same and "with" not in o:
                    o.update(action="same", **{"with": {"id": e["id"], "version": e["version"]}})
            if refused:
                checks = d.checks.setdefault("observations", validation.Outcome(1, 1))
                checks.accepted -= 1
                checks.reject(validation.REFUSED_BEFORE)
            else:
                kept.append(o)
        d.observations = kept

    def _prepare_compare(self, p, existing):
        new, old = [], {}
        for o in sorted(p.draft.observations, key=lambda o: not o.get("mend")):     # a correction needs its note most
            if o.get("mend"):
                ranked = corrections.rank(o, existing)
                o["fixes"] = corrections.meant(ranked) if ranked else []
            found = [] if "with" in o or o.get("feeling") and o.get("event") else ex.candidates(o, existing)
            fits = [e for e, _ in found if e["id"] in old or len(old) < ex.CANDIDATES_ALL]
            if fits:
                new.append(o)
                old.update({e["id"]: e for e in fits})
        if new:
            names = {c["id"]: c["name"] for c in contexts_repo.list_contexts(self.store)}
            text, p.labels["compare"] = ex.compare_request(new, list(old.values()), names)
            p.more.append(HelperJob("compare", ex.COMPARE_SYSTEM, text, ex.compare_schema(p.labels["compare"]), {}))

    def _prepare_overviews(self, p):
        """Sections with something new, unless the user wrote their overview: that one stays theirs."""
        mended = {o["fixes"][0] for o in p.draft.observations if len(o.get("fixes") or ()) == 1 and (o["mend"].explicit or o["mend"].wrong)}
        sections = []
        for cid in dict.fromkeys(c for o in p.draft.observations if "with" not in o for c in o["context_ids"]):
            context = self.context(cid)
            view = personal_repo.overview(self.store, context) if context else None
            if context is None or view and view["origin"] == "user_entry":
                continue
            notes = [{"id": o["key"], "text": o["text"], "date": o["date"], "status": o["status"], "told": clock.today().isoformat()}
                     for o in p.draft.observations if cid in o["context_ids"] and "with" not in o]
            notes += [{"id": e.id, "text": e.text, "date": e.date, "status": e.status, "told": e.told}
                      for e in reversed(personal_repo.history(self.store, context))
                      if e.status in ("confirmed", "tentative") and e.id not in mended]     # an overview doesn't rest on what was corrected
            sections.append({"context": context, "previous": view["overview"] if view else "", "notes": notes})
        if sections:
            text, p.labels["overviews"] = ex.overview_request(sections)
            p.more.append(HelperJob("overviews", ex.OVERVIEW_SYSTEM, text, ex.overview_schema(p.labels["overviews"]), {}))

    def approve_more(self, sid, purposes):
        """Runs the second round. An empty choice saves without it: every new entry then stands on its own."""
        p = self.processing_for(sid)
        if p is None or p.state != "review_more":
            raise ValueError("Nothing is waiting for review.")
        jobs = [j for j in p.more if j.purpose in purposes]
        p.draft.jobs.update({j.purpose: "skipped" for j in p.more})
        if not jobs:
            self._finish(p)
            return
        if p.destination != self._helper_destination():
            raise ValueError("The sub-agent changed in Settings. Prepare the review again.")
        p.state = "running"

        def read(job, data):
            if job.purpose == "overviews":
                return ex.parse_overviews(data, p.labels["overviews"])
            return True, ex.apply_decisions(data, p.labels["compare"])

        def then(results, failed):
            p.draft.jobs.update({**{k: "done" for k in results}, **{k: "failed" for k in failed}})
            p.draft.overviews = results["overviews"][0] if "overviews" in results else []
            p.draft.checks.update({k: found[1] for k, found in results.items()})
            self._finish(p)

        self._start(p, jobs, read, then)

    # ------------------------------------------------------------------ 4. commit
    def save_processing(self, sid):
        """Tries again to write a finished draft that couldn't be saved. Nothing is sent."""
        p = self.processing_for(sid)
        if p is None or p.state != "unsaved":
            raise ValueError("There is nothing to save.")
        self._finish(p)

    def _finish(self, p):
        p.state = "unsaved"
        self._draft_ready(p.sid, p.revision, p.draft)

    def _draft_ready(self, sid, revision, draft):
        s = self.session(sid)
        if s is None or s["state"] != "ended" or s["revision"] != revision:
            return                                          # returned to the chat or deleted meanwhile
        if s["persistence"] == "session_only":
            self._drop_processing(sid)
            self.pending_commits[sid] = (revision, draft)
            self.listener(self._event("review_ready", sid, {"revision": revision, "committed": False}))
            return
        try:
            self._commit(sid, revision, draft)
        except Exception as e:  # noqa: BLE001 - shown on the summary page; the session stays ended
            self.listener(self._event("review_failed", sid, {"revision": revision, "code": "failed", "message": str(e),
                                                             "reason": getattr(e, "code", validation.PERSISTENCE)}))
            return
        self.listener(self._event("review_ready", sid, {"revision": revision, "committed": True}))

    def _commit(self, sid, revision, draft):
        out = session_commit.apply(self.store, self.conn_for(sid), sid, revision, draft, clock.today().isoformat())
        self.pending_commits.pop(sid, None)
        self._drop_processing(sid)
        return out

    def _drop_processing(self, sid):
        p = self.processing.pop(sid, None)
        if p is not None and p.token is not None:
            p.token.cancel()

    def pending_commit(self, sid=None):
        """For a session-only chat: the draft waiting for Save to this device, or None."""
        entry = self.pending_commits.get(sid or self.current.id)
        return entry[1] if entry else None

    def save_pending_commit(self, sid):
        revision, draft = self.pending_commits[sid]
        return self._commit(sid, revision, draft)

    def write_summary_myself(self, sid, summary):
        """Commits the user's own summary. Other jobs that already succeeded are kept; otherwise nothing is added to
        contexts or goals. The feeling chosen for the session counts as their own report."""
        p = self.processing_for(sid)
        draft = p.draft if p else session_commit.Draft()
        if p and p.state == "partial":
            self._collect(p)
            self._drop_corrected(draft, p.frozen)
            self._drop_repeats(draft, personal_repo.observations_in(
                self.store, {c for o in draft.observations for c in o["context_ids"]}))
        elif p and not p.more and p.state != "unsaved":     # nothing complete yet
            draft = session_commit.Draft(feelings=[e for e in p.draft.feelings if e["source"] == "session_feeling"])
        draft.summary = summary.strip()
        return self._commit(sid, self.session(sid)["revision"], draft)

    def close_without_summary(self, sid):
        """Ends the session with no summary and no changes to contexts, goals or Mental State."""
        return self._commit(sid, self.session(sid)["revision"], session_commit.Draft())

    def last_commit(self, sid=None):
        sid = sid or self.current.id
        return session_commit.latest(self.conn_for(sid), sid) if sid else None

    def commit_details(self, sid=None):
        """What the latest commit added, as it is stored now (session_commit.details)."""
        commit = self.last_commit(sid)
        return session_commit.details(self.store, self.conn_for(commit["session_id"]), commit) if commit else None

    def undo_commit(self, sid):
        """Reverses the latest commit's changes (see session_commit.undo)."""
        return session_commit.undo(self.store, self.conn_for(sid), sid)

    # ------------------------------------------------------------------ back to the conversation
    def return_to_chat(self, sid):
        """Leaves an ended session that hasn't been committed yet; a new revision starts."""
        conn = self.conn_for(sid)
        if srepo.get_session(conn, sid)["state"] != "ended":
            raise ValueError("only an ended session can return to the chat")
        self._drop_processing(sid)
        self.pending_commits.pop(sid, None)
        srepo.set_state(conn, sid, "open")
        srepo.bump_revision(conn, sid)

    def continue_session(self, sid):
        """Opens a committed session for more conversation. What the commit saved stays saved, the provider
        conversation is kept (the next send resumes it), and the next End session covers only the turns that come
        after this point."""
        conn = self.conn_for(sid)
        s = srepo.get_session(conn, sid)
        if s is None or s["state"] != "reviewed":
            raise ValueError("only a finished session can be continued")
        srepo.set_state(conn, sid, "open")
        srepo.bump_revision(conn, sid)
