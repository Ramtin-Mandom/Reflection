"""Controller part: patterns. Three uses, each with its own switch, all off at first.

- **The review after End session** ("pattern_review"). The session is saved first and never waits for this. Then everything is checked on this
  computer, and the user sees the exact requests for the sub-agent: new occasions against known patterns, and pages to look for new ones. What comes
  back is checked, a second reviewed request looks for what speaks against it, and the user decides about each difference. Accepted ones are
  written in one transaction that belongs to the session's commit, so its Undo takes them back too.
- **In a chat** ("pattern_chat"). At most one approved text is looked up locally (`pattern_repo.lookup`) and shown in the request preview. No extra call.
- **An investigation** ("pattern_investigate"), only when the user starts one. Every step is reviewed, and nothing is stored before the user decides.

Each answered request is kept as a checkpoint under a key made of its exact input, so work that was interrupted goes on where it stopped and
nothing is asked twice. A checkpoint is dropped with the notes it came from. Late answers, and answers about notes that changed meanwhile, are not used.
"""
import hashlib
import json
import time
from dataclasses import dataclass, field

from app import clock, contexts_repo, db, entity_repo, links_repo, personal_repo, safety, tree_repo
from app import eligible as eligible_mod
from app import pattern_extract as px
from app import pattern_repo as repo
from app import pattern_rules as rules
from app.cancel import Cancelled

TIMEOUT = 300
CALLS_AT_ONCE = 12              # requests in one approved round; more needs another approval
CLAIMS_PER_CHALLENGE, OTHERS = 4, 6
MAX_ROOTS, MAX_CONTEXTS, MAX_HOPS = 5, 10, 2
HELP_FIRST = "This sounds urgent. Nothing was sent. Please look at the help options first."
WRAPPER_TOKENS = 40             # the title and the marks of one section in a request


@dataclass
class Batch:
    """One request to the sub-agent. `state`: waiting, unknown (sent, no answer), done, failed or stale (its notes changed)."""
    purpose: str
    text: str
    labels: px.Labels
    key: str
    state: str = "waiting"
    result: object = None
    error: str = ""


@dataclass
class Change:
    """One difference the user decides about. `kind`: new, update, state or relation."""
    id: str
    kind: str
    title: str
    spec: dict = None
    pattern: str = ""
    rev: int = 0
    why: str = ""
    card: str = ""              # what an agent would then read in a chat
    value: str = ""             # state: the suggested lifecycle; relation: the other pattern
    notes: list = field(default_factory=list)
    choice: str = ""            # explore, agree, accept, leave or reject


@dataclass
class Run:
    """`state`: review, running, incomplete, challenge (the second request waits for review), differences or done."""
    id: str
    commit_id: str
    destination: dict
    excluded: tuple
    contexts: tuple
    events: dict
    audited: list
    batches: list
    deferred: int = 0           # pages that didn't fit this round
    state: str = "review"
    token: object = None
    challenges: list = field(default_factory=list)
    changes: list = field(default_factory=list)
    weighed: list = field(default_factory=list)
    coverage: dict = field(default_factory=dict)
    skipped: list = field(default_factory=list)     # accepted, but changed before it was written

    @property
    def waiting(self):
        return [b for b in (self.challenges or self.batches) if b.state != "done"]


@dataclass
class Investigation:
    """`state`: sections, scope, evidence, reconstruct, running, table, challenge, question, conclude, decide or too_little. In memory only until the user decides."""
    id: str
    question: str
    destination: dict
    contexts: tuple
    since: str = ""
    state: str = "scope"
    batch: Batch = None
    token: object = None
    scope: dict = field(default_factory=dict)
    events: dict = field(default_factory=dict)
    left_out: int = 0
    more: bool = False
    spec: dict = None
    alternatives: list = field(default_factory=list)
    exceptions: list = field(default_factory=list)
    asked: str = ""
    unknown: str = ""
    verdict: str = ""
    result: dict = field(default_factory=dict)
    before: str = ""            # the state to go back to after a failure
    calls: int = 0
    note_id: str = ""
    partial_answers: int = 0


def _key(*parts):
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:40]


class PatternMixin:
    pattern_run = None
    investigation = None
    pattern_trace = None        # tests and the benchmark set a dict to see how long the lookup took

    # ------------------------------------------------------------------ the collection
    def patterns(self):
        """Every pattern with its counts and the lists it belongs in, for the page."""
        today, out = clock.today(), []
        active = {g["id"] for g in self.goals() if g["status"] == "active"}
        for p in repo.listed(self.store):
            spec = repo.load(self.store, p["id"])
            found = rules.counts(spec)
            out.append({**p, "spec": spec, "counts": found, "describe": rules.describe(found), "queues": rules.queues(spec, p, today, active),
                        "standing": rules.standing(spec, p["review_days"], today)})
        return out

    def pattern(self, pid):
        """One pattern with everything its page shows, or None."""
        p = repo.get(self.store, pid)
        if p is None:
            return None
        spec, today = repo.load(self.store, pid), clock.today()
        found = rules.counts(spec)
        revs, decisions = repo.history(self.store, pid)
        return {**p, "spec": spec, "counts": found, "describe": rules.describe(found), "benefits": rules.effects(found, "helpful"), "costs": rules.effects(found, "harmful"),
                "trend": rules.trend(spec), "standing": rules.standing(spec, p["review_days"], today), "queues": rules.queues(spec, p, today, {g["id"] for g in self.goals() if g["status"] == "active"}), "suggest": rules.suggestion(spec, p),
                "split": rules.opposite(spec), "card": repo.card(self.store, pid), "revisions": revs, "decisions": decisions, "snapshots": repo.snapshots(self.store, pid),
                "lineage": repo.lineage(self.store, pid), "relations": [x for x in repo.relations(self.store, pid) if x["status"] != "declined"]}

    def pattern_notes(self, skip=(), limit=60):
        """The user's own notes a pattern can rest on, newest first."""
        ids = [c["id"] for c, *_ in self.pattern_contexts()]
        return [o for o in personal_repo.observations_in(self.store, ids) if o["id"] not in skip and o["speaker"] == "user" and o["origin"] != "model_inference"
                and o["status"] in ("confirmed", "tentative")][:limit]

    def add_pattern(self, title, claim, context_ids, note_ids, kind="behavior", occurred="yes"):
        """The user writes a pattern down themself, from notes they chose. One occasion each, whatever is told in several notes."""
        spec = repo.blank(title, claim, kind, context_ids, origin="user_entry")
        for oid in note_ids:
            self._add_note(spec, oid, occurred)
        if not spec["cases"]:
            raise ValueError("Choose at least one note that tells of it.")
        with self.store:
            return repo.create(self.store, spec, "candidate", "none", reason="written by you")

    def _add_note(self, spec, oid, occurred="unknown"):
        o = personal_repo.observation(self.store, oid)
        if o is None or o["status"] not in ("confirmed", "tentative") or o["speaker"] != "user" or o["origin"] == "model_inference":
            raise ValueError("Only your own notes can show that something happened.")
        key = repo._note(self.store, oid)["event"]
        px.join_cases(spec, [repo.case(key, [oid], occurred, date=o["event_date"] or "")])
        have = {c["id"] for c in spec["contexts"]}
        spec["contexts"] += [{"id": c, "relation": "include"} for c in o["context_ids"] if c not in have]

    def change_pattern(self, pid, expected_rev, reason="", **changes):
        """The user edits title, claim, aim, unit, rule, kind, cues, contexts or components: a new revision. Its text for chats needs approval again."""
        spec = repo.load(self.store, pid)
        if spec is None:
            raise repo.Conflict("This pattern no longer exists")
        if set(changes) - {"title", "claim", "aim", "unit", "rule", "kind", "cues", "contexts", "components", "goals"}:
            raise ValueError("unknown field")
        if "contexts" in changes:
            changes["contexts"] = [{"id": c, "relation": "include"} for c in changes["contexts"]]
        with self.store:
            rev = repo.revise(self.store, pid, {**spec, **changes, "origin": "user_entry"}, reason or "edited by you", expected_rev)
            repo.set_state(self.store, pid, card_sha="")
            repo.note_edit(self.store, pid, "wording")
        return rev

    def set_case(self, pid, expected_rev, key, occurred=None, impacts=None, remove=False):
        """The user looked at one occasion again: what happened on it, and what came of it. `impacts`: [(dimension, direction, magnitude, outcome, horizon)]."""
        spec = repo.load(self.store, pid)
        case = next((c for c in spec["cases"] if c["key"] == key), None)
        if case is None:
            raise repo.Conflict("This occasion is no longer part of the pattern")
        if remove:
            spec["cases"].remove(case)
        else:
            sources = [e["id"] for e in case["evidence"]]
            spec = repo.rechecked(spec, key, status="confirmed", **({"occurred": occurred} if occurred else {}), **({} if impacts is None else {
                "impacts": [repo.impact(d, side, size, outcome, horizon, sources) for d, side, size, outcome, horizon in impacts]}))
        with self.store:
            rev = repo.revise(self.store, pid, spec, "an occasion checked by you", expected_rev)
            repo.note_edit(self.store, pid, "an occasion")
        return rev

    def add_case(self, pid, expected_rev, observation_id, occurred="unknown"):
        spec = repo.load(self.store, pid)
        self._add_note(spec, observation_id, occurred)
        with self.store:
            repo.note_edit(self.store, pid, "an occasion")
            return repo.revise(self.store, pid, spec, "an occasion added by you", expected_rev)

    def add_try(self, pid, expected_rev, strategy, prediction=""):
        """Something the user wants to try. It is a plan: only a later note can say that it was done and how it went."""
        spec = repo.load(self.store, pid)
        spec["tries"].append({"strategy": strategy, "prediction": prediction, "attempted": "suggested", "outcome": None, "interpretation": "", "sources": []})
        with self.store:
            repo.note_edit(self.store, pid, "something to try")
            return repo.revise(self.store, pid, spec, "something to try", expected_rev)

    def set_pattern(self, pid, **changes):
        with self.store:
            repo.set_state(self.store, pid, **changes)
            repo.note_edit(self.store, pid, ", ".join(changes))

    def decide_pattern(self, pid, decision, reason=""):
        with self.store:
            repo.decide(self.store, pid, decision, reason)

    def pattern_card_text(self, pid, scope_id=""):
        """What an agent would read, for the user to approve or change. Raises ValueError with the reason when there can be none."""
        return rules.card_text(repo.load(self.store, pid), scope_id)

    def use_pattern_in_chats(self, pid, text=None, scope_id=""):
        with self.store:
            repo.publish(self.store, pid, text, scope_id)
            repo.note_edit(self.store, pid, "use in chats")

    def stop_pattern_in_chats(self, pid):
        with self.store:
            repo.stop_in_chats(self.store, pid)
            repo.note_edit(self.store, pid, "use in chats")

    def split_pattern(self, pid, parts):
        with self.store:
            return repo.split(self.store, pid, parts)

    def merge_patterns(self, keep, other):
        with self.store:
            return repo.merge(self.store, keep, other)

    def delete_pattern(self, pid, never_again=False):
        with self.store:
            repo.delete(self.store, pid, never_again)

    def answer_pattern_relation(self, relation_id, accept):
        with self.store:
            repo.answer_relation(self.store, relation_id, accept)

    def refused_patterns(self):
        return self.store.execute("SELECT COUNT(*) FROM pattern_suppressions").fetchone()[0]

    def allow_refused_patterns(self):
        with self.store:
            return repo.allow_again(self.store)

    # ------------------------------------------------------------------ in a chat
    def patterns_here(self):
        return self.pref("pattern_chat") == "1" and not (self.session_consent().get("patterns") or {}).get("closed")

    def set_patterns_here(self, on):
        """Keeps every pattern out of this session, or allows them again."""
        consent = self.session_consent()
        consent["patterns"] = {**(consent.get("patterns") or {}), "closed": not on}
        self._save_consent(consent)

    def drop_pattern_here(self, pid):
        consent = self.session_consent()
        old = consent.get("patterns") or {}
        consent["patterns"] = {**old, "off": sorted({*old.get("off", []), pid})}
        self._save_consent(consent)

    def _pattern_cards(self, text, elig, sections, delivered, used_tokens):
        """The approved texts that fit this message, inside what is left of its budget for background. A failure only means there are none."""
        if elig is None or not self.patterns_here():
            return []
        limits = repo.DEEP_CARDS if self.broad_recall() else repo.NORMAL_CARDS
        room = self.recall_budget().evidence_tokens - used_tokens - WRAPPER_TOKENS
        began = time.perf_counter()
        try:
            found = repo.lookup(self.store, text, [c["id"] for c in sections], elig, delivered, (self.session_consent().get("patterns") or {}).get("off", ()), room, limits)
        except Exception:  # noqa: BLE001 - background is optional; the message goes on without it
            found = []
        if self.pattern_trace is not None:
            self.pattern_trace.update(ms=(time.perf_counter() - began) * 1000, cards=[c.id for c in found], tokens=sum(c.tokens for c in found))
        return found

    def _cards_hold(self, p):
        """Right before sending: whether every pattern in the prepared request may still be used exactly as it is."""
        return not p.cards or self.patterns_here() and repo.still_valid(self.store, p.cards, self.who_is_meant(p.text).eligible)

    # ------------------------------------------------------------------ the review: prepare
    def pattern_review_open(self, sid=None):
        """The commit of this session that a pattern review can follow, or None. It is offered once per formal ending."""
        s, commit = self.session(sid), self.last_commit(sid)
        if self.pref("pattern_review") != "1" or not s or s.get("mode") == "yapping" or commit is None or commit["undone_utc"]:
            return None
        known = self.store.execute("SELECT 1 FROM session_commits WHERE id = ? UNION SELECT 1 FROM commit_receipts WHERE commit_id = ?", (commit["id"], commit["id"])).fetchone()
        if known is None:                                   # nothing of a session-only chat was saved, so nothing on the disk may point at it
            return None
        done = self.store.execute("SELECT 1 FROM pattern_runs WHERE commit_id = ? AND state = 'done'", (commit["id"],)).fetchone()
        return None if done else commit["id"]

    def unfinished_pattern_runs(self):
        """Reviews that were stopped or interrupted: [{"commit_id", "done", "total", "created_utc"}], newest first."""
        at = self.pattern_run.id if self.pattern_run and self.pattern_run.state != "done" else ""
        return [dict(r) for r in self.store.execute(
            "SELECT r.id, r.commit_id, r.created_utc, SUM(b.state = 'done') AS done, COUNT(b.op_key) AS total FROM pattern_runs r LEFT JOIN pattern_run_batches b ON b.run_id = r.id "
            "WHERE r.kind = 'review' AND r.state IN ('running', 'incomplete', 'differences') AND r.id != ? GROUP BY r.id ORDER BY r.created_utc DESC", (at,))]

    def _review_eligible(self, excluded):
        """Sections for automatic use, or, without a tree, every section. A review never needs one the user keeps by hand unless they add it."""
        tree = tree_repo.nodes(self.store)
        chosen = () if any(n.use == "auto" for n in tree.values()) else [i for i, n in tree.items() if n.use != "excluded" and i not in excluded]
        return eligible_mod.resolve(self.store, chosen, excluded)

    def prepare_pattern_review(self, commit_id, excluded=()):
        """Checks everything on this computer and prepares the first requests. Nothing is sent. Returns the `Run`."""
        if self.pattern_run and self.pattern_run.state == "running":
            raise ValueError("A pattern review is already running.")
        elig, today = self._review_eligible(excluded), clock.today()
        names = {i: n.label for i, n in elig.tree.items()}
        with self.store:
            audited = repo.audit(self.store, [p for p in repo.listed(self.store) if p["lifecycle"] != "retired"], today)
        events = repo.usable_events(self.store, elig)
        covered = {tuple(r) for r in self.store.execute("SELECT s.observation_id, s.observation_version FROM pattern_batch_sources s JOIN pattern_run_batches b ON b.op_key = s.op_key JOIN "
                                                        "pattern_runs r ON r.id = b.run_id WHERE b.purpose = 'discovery' AND b.state = 'done' AND r.state = 'done'")}
        new = [e for e in events if any((n["id"], n["version"]) not in covered for n in e["notes"])]
        reason = self.role_block_reason("sub", persistence="saved")
        batches = [] if reason else self._inventory(commit_id, audited, events, new, elig, names) + self._discovery(commit_id, events, new, elig, names)
        left = [b for b in batches if b.state != "done"]
        deferred = left[CALLS_AT_ONCE:]
        row = self.store.execute("SELECT id FROM pattern_runs WHERE commit_id = ? AND state IN ('running', 'incomplete', 'differences')", (commit_id,)).fetchone()
        self.pattern_run = run = Run(row[0] if row else db.new_id(), commit_id, {} if reason else self._helper_destination(), tuple(excluded), elig.allowed, {e["key"]: e for e in events}, audited,
                                     [b for b in batches if b not in deferred], len(deferred))
        run.coverage = {"patterns": len(audited), "events": len(events), "new_events": len(new), "blocked_reason": reason}
        self._count(run)
        if not run.waiting:
            self._weigh(run)
        return run

    def _batch(self, commit_id, contexts, purpose, text, labels):
        """A request, answered already when the very same one was before."""
        versions = sorted(labels.versions().items())
        b = Batch(purpose, text, labels, _key(commit_id, sorted(contexts), rules.POLICY, purpose, px.SYSTEMS[purpose], versions, text))
        r = self.store.execute("SELECT state, result_json, error FROM pattern_run_batches WHERE op_key = ?", (b.key,)).fetchone()
        if r and r["state"] == "done" and r["result_json"]:
            b.state, b.result = "done", json.loads(r["result_json"])
        elif r:
            b.state, b.error = r["state"], r["error"]
        return b

    def _inventory(self, commit_id, audited, events, new, elig, names):
        """Patterns that something new may belong to, or that rest on something that changed. The others need no request."""
        by_key, rows = {e["key"]: e for e in events}, []
        for a in audited:
            p = repo.get(self.store, a["id"])
            if p["verdict"] in ("rejected", "disagree") or p["muted"] or not self._may_send(a["spec"], elig):
                continue
            opened = [by_key[c["key"]] for c in a["spec"]["cases"] if c["key"] in by_key and any(not e["ok"] for e in c["evidence"])]
            found = opened + px.near(a["spec"], new, px.BATCH_RECORDS - 1, [e["key"] for e in opened])
            if found:
                a["state"] = "due" if a["state"] in ("unchanged", "changed") else a["state"]
                rows.append((a, found))
        out = []
        for page in px.pages(rows, lambda r: sum(map(px.event_size, r[1])) + 40 * (1 + len(r[0]["spec"]["cases"]))):
            shared = {e["key"]: e for _, found in page for e in found}
            out.append(self._batch(commit_id, elig.allowed, "inventory", *px.inventory_request([(a["id"], a["spec"]) for a, _ in page], list(shared.values()), names)))
        return out

    def _may_send(self, spec, elig):
        return all(e["id"] not in elig.notes and set(e["context_ids"]) & set(elig.allowed) for c in spec["cases"] for e in c["evidence"])

    def _discovery(self, commit_id, events, new, elig, names):
        """Pages of new occasions. A page with room gets earlier ones that share words with it, so that something repeated is seen as such."""
        known, out = [], []
        for p in repo.listed(self.store):
            if p["verdict"] not in ("rejected", "disagree") and self._may_send(repo.load(self.store, p["id"]), elig):
                known.append(f"{p['title']}: {p['claim']}")
        fresh = {e["key"] for e in new}
        old = [e for e in events if e["key"] not in fresh]
        for page in px.pages(new, px.event_size):
            room = px.BATCH_TOKENS - sum(map(px.event_size, page))
            for e in px.near(repo.blank(" ".join(n["text"] for x in page for n in x["notes"]), ""), old, px.BATCH_RECORDS - len(page)):
                if px.event_size(e) <= room:
                    page = [*page, e]
                    room -= px.event_size(e)
            if len(page) > 1:
                out.append(self._batch(commit_id, elig.allowed, "discovery", *px.discovery_request(sorted(page, key=lambda e: (e["date"], e["key"])), names, known)))
        return out

    # ------------------------------------------------------------------ the review: run
    def approve_pattern_review(self):
        """Sends the requests the user just saw, one after the other. A chat goes first between them."""
        run = self.pattern_run
        if run is None or run.state not in ("review", "challenge", "incomplete") or not run.waiting:
            raise ValueError("Nothing is waiting for review.")
        if run.destination != self._helper_destination():
            raise ValueError("The sub-agent changed in Settings. Prepare the review again.")
        if not self._review_state_holds(run):
            raise ValueError("Something in it changed. Prepare the review again.")
        todo, now = run.waiting, db.utc_now()
        with self.store:
            self.store.execute("INSERT INTO pattern_runs(id, kind, commit_id, scope_json, policy, state, created_utc, updated_utc) VALUES(?,'review',?,?,?,'running',?,?) ON CONFLICT(id) DO "
                               "UPDATE SET state = 'running', updated_utc = excluded.updated_utc", (run.id, run.commit_id, json.dumps(sorted(run.contexts)), rules.POLICY, now, now))
            self._store_batches(run, todo)
        run.state = "running"
        self._submit(run, todo, lambda: self._round_done(run), lambda: self.pattern_run is run)

    def _review_state_holds(self, run):
        """The sections and notes of every request are still what the user saw."""
        return set(self._review_eligible(run.excluded).allowed) == set(run.contexts) and all(self._fresh(b) for b in run.waiting)

    def _store_batches(self, run, batches):
        d = run.destination
        for n, b in enumerate(batches):
            self.store.execute("INSERT INTO pattern_run_batches(op_key, run_id, purpose, position, provider, model, effort, request_text, created_utc) VALUES(?,?,?,?,?,?,?,?,?) ON "
                               "CONFLICT(op_key) DO UPDATE SET state = 'waiting', error = '', request_text = excluded.request_text, run_id = excluded.run_id",
                               (b.key, run.id, b.purpose, n, d["provider"], d["model"], d["effort"], b.text, db.utc_now()))
            self.store.executemany("INSERT OR REPLACE INTO pattern_batch_sources VALUES(?,?,?)", [(b.key, i, v) for i, v in b.labels.versions().items()])

    def _fresh(self, b):
        """Whether every note of a request still is what was sent."""
        have = b.labels.versions()
        now = {r["id"]: r["version"] for r in repo._in(self.store, "SELECT id, version FROM personal_observations WHERE status IN ('confirmed', 'tentative') AND id IN", list(have))}
        return now == have

    def _submit(self, owner, batches, then, current):
        """Runs requests one after the other on their own lane. Each answer is checked and kept as soon as it is there."""
        mine, d = [], dict(owner.destination)
        jobs = [(b, b.purpose, b.text, b.labels) for b in batches]

        def live():
            return bool(mine) and owner.token is mine[0] and current()

        def mark(b, state, error="", result=None):
            if not live():
                return
            if state == "done" and not self._fresh(b):
                state, error, result = "stale", "changed", None
            b.state, b.error, b.result = state, error, result
            if isinstance(owner, Investigation) and error == "dropped":
                owner.partial_answers += 1
            with self.store:
                self.store.execute("UPDATE pattern_run_batches SET state = ?, error = ?, result_json = ? WHERE op_key = ?",
                                   (state, error, json.dumps(result) if result is not None else "", b.key))
            self.listener(self._event("pattern_progress"))

        def work(token):
            for b, purpose, text, labels in jobs:
                if token.cancelled:
                    raise Cancelled()
                sent = []

                def started(b=b, sent=sent):
                    sent.append(True)
                    self.jobs.post(mark, b, "unknown", "unknown")
                try:
                    data = self._helper_send(d["provider"], d["effort"], px.SYSTEMS[purpose], text, px.answer_schema(purpose, labels), token, False, TIMEOUT, started)
                    result, dropped = px.READERS[purpose](data, labels)
                    self.jobs.post(mark, b, "done", "dropped" if dropped else "", result)
                except Cancelled:
                    raise
                except Exception as e:  # noqa: BLE001 - one failed request doesn't lose the others
                    code = getattr(e, "code", "malformed")
                    self.jobs.post(mark, b, "unknown" if code == "unknown" else "failed", code)

        def done(_=None):
            if live():
                owner.token = None
                then()

        def stopped(_=None):
            if live():
                owner.token = None
                owner.state = "incomplete" if isinstance(owner, Run) else owner.before
                self._save_run(owner)
                self.listener(self._event("pattern_progress"))
        owner.token = self.jobs.submit(work, done, stopped, stopped, lane="patterns")
        mine.append(owner.token)

    def _save_run(self, run):
        state = {"running": "running", "challenge": "incomplete", "review": "incomplete"}.get(run.state, run.state) if isinstance(run, Run) else "done"
        self._count(run) if isinstance(run, Run) else None
        with self.store:
            self.store.execute("UPDATE pattern_runs SET state = ?, coverage_json = ?, updated_utc = ? WHERE id = ?",
                               (state, json.dumps(getattr(run, "coverage", {})), db.utc_now(), run.id))

    def _count(self, run):
        """What was really covered. A page that wasn't read never counts as checked."""
        pages = [b for b in run.batches if b.purpose == "discovery"]
        states = [a["state"] for a in run.audited]
        run.coverage.update(
            pages_done=sum(b.state == "done" for b in pages), pages=len(pages), requests=len(run.batches) + len(run.challenges), deferred=run.deferred,
            partial=sum(b.state == "done" and b.error == "dropped" for b in (*run.batches, *run.challenges)),
            failed=sum(b.state in ("failed", "unknown", "stale") for b in (*run.batches, *run.challenges)), unchanged=states.count("unchanged"),
            waiting=states.count("due") + states.count("unresolved") + states.count("blocked"), checked=len(states) - (states.count("due") if any(
                b.purpose == "inventory" and b.state != "done" for b in run.batches) else 0))

    def stop_pattern_review(self):
        """Stops after the request that is running. What was answered stays."""
        if self.pattern_run and self.pattern_run.token:
            self.pattern_run.token.cancel()

    def drop_pattern_review(self):
        """The user leaves this review. Answers that arrived stay as checkpoints, so it can be taken up again."""
        run, self.pattern_run = self.pattern_run, None
        if run and run.token:
            run.token.cancel()
        if run and run.state != "done":
            run.state = "incomplete"
            self._save_run(run)

    def finish_pattern_review_early(self):
        """Goes on without the requests that failed, or without the second reading. The receipt says what wasn't covered."""
        run = self.pattern_run
        if run is None or run.state not in ("incomplete", "challenge"):
            raise ValueError("There is nothing to finish.")
        self._after_challenge(run) if run.challenges else self._weigh(run)

    def _round_done(self, run):
        if any(b.state != "done" for b in (run.challenges or run.batches)):
            run.state = "incomplete"
            self._save_run(run)
            self.listener(self._event("pattern_progress"))
        elif run.challenges:
            self._after_challenge(run)
        else:
            self._weigh(run)

    # ------------------------------------------------------------------ the review: what it means
    def _weigh(self, run):
        """Puts the answers together with what is stored and prepares the request that looks for what speaks against it."""
        by_id, found, items = {a["id"]: a for a in run.audited}, [], []
        for b in run.batches:
            if b.state == "done" and b.purpose == "discovery":
                found += b.result
            elif b.state == "done":
                for pid, answer in b.result.items():
                    a = by_id.get(pid)
                    if a is None:
                        continue
                    a.update(state="updated" if answer["cases"] else answer["state"], why=answer["reason"])
                    if answer["cases"]:
                        items.append(self._updated(a, answer["cases"]))
        shelved = [repo.load(self.store, p["id"]) for p in repo.listed(self.store) if p["lifecycle"] == "retired"]
        for spec in px.join_candidates(found):
            twin = next((a for a in run.audited if px.same_finding(a["spec"], spec)), None)
            if twin is None and any(px.rests_on(old, spec) for old in shelved):
                continue                                    # put away by the user, who alone brings it back
            if twin:                                        # the user has it already: only its occasions can be new
                mine = next((i for i in items if i["pattern"] == twin["id"]), None)
                have = {c["key"] for c in (mine["spec"] if mine else twin["spec"])["cases"]}
                extra = [c for c in spec["cases"] if c["key"] not in have]
                if mine:
                    px.join_cases(mine["spec"], extra)
                elif extra and not self._refused(twin["id"]) and not repo.get(self.store, twin["id"])["muted"]:
                    items.append(self._updated(twin, [["", c] for c in extra]))
            elif not repo.suppressed(self.store, spec):
                items.append({"key": db.new_id(), "pattern": "", "rev": 0, "spec": spec, "why": ""})
        for i in items:
            repo.hydrate(self.store, i["spec"])
        run.weighed = [i for i in items if i["pattern"] or self._promising(i["spec"], run)]
        run.coverage["too_few"] = len(items) - len(run.weighed)
        doubtful = [i for i in run.weighed if not i["pattern"] or self._material(i, by_id)]
        run.challenges = []
        for page in px.pages(doubtful, lambda i: sum(px.event_size(run.events[c["key"]]) for c in i["spec"]["cases"] if c["key"] in run.events), CLAIMS_PER_CHALLENGE):
            others = {e["key"]: e for i in page for e in px.near(i["spec"], run.events.values(), OTHERS)}
            text, labels = px.challenge_request([(i["pattern"] or _key(i["spec"]["title"], i["spec"]["claim"]), i["spec"]) for i in page], run.events, list(others.values()))
            run.challenges.append(self._batch(run.commit_id, run.contexts, "challenge", text, labels))
        if any(b.state != "done" for b in run.challenges):
            run.state = "challenge"
            self._save_run(run)
            self.listener(self._event("pattern_progress"))
        else:
            self._after_challenge(run)

    def _refused(self, pid):
        return repo.get(self.store, pid)["verdict"] in ("rejected", "disagree")

    @staticmethod
    def _updated(a, cases):
        spec = json.loads(json.dumps(a["spec"]))
        at = {c["key"]: c for c in spec["cases"]}
        for key, c in cases:
            mine = at.get(key or c["key"])
            if mine is None:
                px.join_cases(spec, [c])
                continue
            if any(not e["ok"] for e in mine["evidence"]):          # its note was corrected: it is read afresh
                mine.update(occurred=c["occurred"], impacts=[], evidence=[e for e in mine["evidence"] if e["ok"] and e["id"] not in {x["id"] for x in c["evidence"]}])
            px.absorb(mine, c)
        return {"key": a["id"], "pattern": a["id"], "rev": a["spec"]["rev"], "spec": spec, "why": a["why"]}

    def _promising(self, spec, run):
        """Enough occasions, or nearly enough with others that may belong to it on another page."""
        found = rules.counts(spec)
        return rules.enough(found) or found["occurred"] >= 2 and bool(px.near(spec, run.events.values(), 1))

    @staticmethod
    def _material(item, by_id):
        old = by_id[item["pattern"]]["spec"]
        sizes = {(c["key"], i["dimension"], i["horizon"]) for c in old["cases"] for i in c["impacts"]}
        return rules.describe(rules.counts(old)) != rules.describe(rules.counts(item["spec"])) or any(
            (i["magnitude"] or 0) >= 3 and (c["key"], i["dimension"], i["horizon"]) not in sizes for c in item["spec"]["cases"] for i in c["impacts"])

    def _after_challenge(self, run):
        """The differences the user decides about. A finding the second reading didn't bear out isn't suggested."""
        answers = {}
        for b in run.challenges:
            if b.state == "done":
                answers.update(b.result)
        run.changes, refuted = [], 0
        for i in run.weighed:
            spec, notes = i["spec"], []
            x = answers.get(i["pattern"] or _key(spec["title"], spec["claim"]))
            if x:
                px.join_cases(spec, [c for c in x["missing"] if c["key"] in run.events])
                spec["components"] += [{"kind": "exception", "text": e["text"], "status": "confirmed", "sources": e["sources"]} for e in x["exceptions"]
                                       if e["text"] not in {p["text"] for p in spec["components"]}]
                if x["verdict"] == "narrow":
                    notes.append(f"The second reading suggests a narrower wording than: “{spec['claim']}”")
                    spec["claim"] = x["narrower"]
                elif x["verdict"] != "holds":
                    notes.append(f"The second reading isn't convinced: {x['reason'] or 'the occasions do not settle it'}")
                notes += [f"Another explanation: {t}" for t in x["alternatives"]] + ([f"Worth asking yourself: {x['question']}"] if x["question"] else [])
            elif not i["pattern"] or any(b.state != "done" for b in run.challenges):
                notes.append("No second reading looked for exceptions yet.")
            repo.hydrate(self.store, spec)
            if not i["pattern"] and (x and x["verdict"] == "reject" or not rules.enough(rules.counts(spec))):
                refuted += 1
                continue
            p = repo.get(self.store, i["pattern"]) if i["pattern"] else None
            card = ""
            if p and p["use_chat"]:
                try:
                    card = rules.card_text(spec)
                except ValueError:
                    pass
            run.changes.append(Change(i["key"], "update" if p else "new", spec["title"], spec, i["pattern"], i["rev"], i["why"], card, notes=notes))
        for a in run.audited:
            if a["suggest"]:
                run.changes.append(Change(f"state-{a['id']}", "state", a["spec"]["title"], a["spec"], a["id"], a["spec"]["rev"], a["why"], value=a["suggest"]))
        run.changes += self._related(run)
        run.coverage["refuted"] = refuted
        run.state = "differences" if run.changes else "done"
        self._save_run(run)
        self._forget_answers(run)
        self.listener(self._event("pattern_progress"))

    def _related(self, run):
        """Two patterns that came up together on two occasions from different conversations. Only a suggestion, and never a cause."""
        rows = [(a["id"], a["spec"]) for a in run.audited if not self._refused(a["id"])]
        out = []
        at = {pid: {c["key"]: c for c in rules.comparable(spec) if c["occurred"] == "yes"} for pid, spec in rows}
        known = {frozenset((r[0], r[1])) for r in self.store.execute("SELECT from_pattern, to_pattern FROM pattern_relations WHERE kind = 'together'")}
        by_event = {}
        for pid, cases in at.items():
            for k in cases:
                by_event.setdefault(k, []).append(pid)
        pairs = {(a, b) for ids in by_event.values() for n, a in enumerate(ids) for b in ids[n + 1:]}
        titles = {pid: spec["title"] for pid, spec in rows}
        for a, b in sorted(pairs):
            both = at[a].keys() & at[b].keys()
            told = {e["told"] for k in both for e in at[a][k]["evidence"]}
            if len(both) >= 2 and len(told) >= 2 and frozenset((a, b)) not in known:
                out.append(Change(f"relation-{a}-{b}", "relation", f"{titles[a]} and {titles[b]}", None, a, 0, f"Both came up on the same {len(both)} occasions.", value=b,
                                  notes=[e["id"] for k in sorted(both) for e in at[a][k]["evidence"]]))
        return out

    # ------------------------------------------------------------------ the review: the user's decisions
    def choose_change(self, change_id, choice, title=None, claim=None, contexts=None):
        """explore (keep it to look at), agree, accept, leave or reject. Title, claim and contexts can be changed or narrowed first."""
        c = next(x for x in self.pattern_run.changes if x.id == change_id)
        if choice not in ({"new": ("explore", "agree", "leave", "reject"), "update": ("accept", "leave")}.get(c.kind, ("accept", "leave"))):
            raise ValueError(choice)
        c.choice = choice
        if c.spec is not None and (title is not None or claim is not None or contexts is not None):
            c.spec = {**c.spec, "title": title or c.spec["title"], "claim": claim or c.spec["claim"]}
            if contexts is not None:                        # narrowed: only occasions told there
                keep = set(contexts)
                c.spec["contexts"] = [x for x in c.spec["contexts"] if x["id"] in keep]
                c.spec["cases"] = [x for x in c.spec["cases"] if any(keep & set(e["context_ids"]) for e in x["evidence"])]
            c.title, c.card = c.spec["title"], ""

    def publish_pattern_review(self, leave_rest=False):
        """Writes what the user accepted, in one transaction with its history. What changed since it was shown is left out and named. Returns the `Run`."""
        run = self.pattern_run
        if run is None or run.state != "differences":
            raise ValueError("There is nothing to save.")
        if not leave_rest and any(not c.choice for c in run.changes):
            raise ValueError("Decide about each one first, or leave the rest as it is.")
        undone = self._commit_undone(run.commit_id)
        if undone:
            raise ValueError("The session this belongs to was undone.")
        run.skipped, saved = [], 0
        elig = self._review_eligible(run.excluded)
        self.store.execute("BEGIN IMMEDIATE")
        try:
            for c in run.changes:
                if c.choice == "leave" and c.kind == "relation":        # remembered, so that it isn't suggested again
                    rid = repo.relate(self.store, c.pattern, c.value, "together", "", c.notes)
                    if rid:
                        repo.answer_relation(self.store, rid, False)
                if c.choice in ("", "leave"):
                    continue
                if c.choice == "reject":
                    repo.suppress(self.store, c.spec)
                elif not self._write_change(run, c, elig):
                    run.skipped.append(c.title)
                    continue
                saved += c.choice != "reject"
            run.coverage.update(saved=saved, open=sum(not c.choice for c in run.changes), skipped=len(run.skipped))
            self._count(run)
            self.store.execute("UPDATE pattern_runs SET state = 'done', coverage_json = ?, updated_utc = ? WHERE id = ?", (json.dumps(run.coverage), db.utc_now(), run.id))
            self.store.execute("UPDATE pattern_run_batches SET result_json = '' WHERE run_id = ?", (run.id,))
            self.store.execute("COMMIT")
        except Exception:
            self.store.execute("ROLLBACK")
            raise
        run.state = "done"
        return run

    def _commit_undone(self, commit_id):
        for conn in (self.store, self.mem):
            r = conn.execute("SELECT undone_utc FROM session_commits WHERE id = ?", (commit_id,)).fetchone()
            if r:
                return bool(r[0])
        return False

    def _write_change(self, run, c, elig):
        """False: something it rests on changed since."""
        p = repo.get(self.store, c.pattern) if c.pattern else None
        if c.pattern and (p is None or c.rev and p["current_rev"] != c.rev):
            return False
        if c.kind == "relation":
            rid = repo.relate(self.store, c.pattern, c.value, "together", "", c.notes, run.commit_id)
            if rid:
                repo.answer_relation(self.store, rid, True)
            return bool(rid)
        if c.kind == "state":
            if c.value != "reconsider":
                repo.set_state(self.store, c.pattern, lifecycle=c.value)
            else:
                repo.set_state(self.store, c.pattern, lifecycle="investigating")
            return True
        for x in c.spec["cases"]:
            for e in x["evidence"]:
                now = self.store.execute("SELECT version, status FROM personal_observations WHERE id = ?", (e["id"],)).fetchone()
                if now is None or e["id"] in elig.notes or e["ok"] and (now["version"] != e["version"] or now["status"] not in ("confirmed", "tentative")):
                    return False
        if p is None:
            pid = repo.create(self.store, c.spec, "candidate", commit_id=run.commit_id, run_id=run.id, reason="found in a pattern review")
            if c.choice == "agree":
                repo.set_state(self.store, pid, verdict="agree", lifecycle="active" if not rules.counts(c.spec)["unresolved"] else "investigating")
            return True
        repo.revise(self.store, c.pattern, c.spec, c.why or "new occasions", c.rev, run.commit_id, run.id)
        repo.snapshot(self.store, c.pattern, clock.today())
        if p["use_chat"] and c.card:                        # the user saw this very text next to the change
            try:
                repo.publish(self.store, c.pattern, c.card)
            except ValueError:
                pass                                        # it stays out of chats until they look at it
        return True

    def _forget_answers(self, run):
        """A review without differences has nothing left to go back to."""
        if run.state == "done":
            with self.store:
                self.store.execute("UPDATE pattern_run_batches SET result_json = '' WHERE run_id = ?", (run.id,))
                if not self.store.execute("SELECT 1 FROM pattern_runs WHERE id = ?", (run.id,)).fetchone():       # nothing had to be sent
                    now = db.utc_now()
                    self.store.execute("INSERT INTO pattern_runs(id, kind, commit_id, scope_json, policy, state, coverage_json, created_utc, updated_utc) VALUES(?,'review',?,?,?,'done',?,?,?)",
                                       (run.id, run.commit_id, json.dumps(sorted(run.contexts)), rules.POLICY, json.dumps(run.coverage), now, now))

    def _drop_pattern_work(self, commit_id=None):
        """An Undo, a restore or the end of the app: nothing that is still running may write any more."""
        run = self.pattern_run
        if run and (commit_id is None or run.commit_id == commit_id):
            token, self.pattern_run = run.token, None
            if token:
                token.cancel()
        if commit_id is None and self.investigation:
            token, self.investigation = self.investigation.token, None
            if token:
                token.cancel()

    def pattern_requests(self, limit=50):
        """What the sub-agent received about patterns, newest first. A request is emptied when a note in it is deleted."""
        return [dict(r) for r in self.store.execute("SELECT purpose, provider, model, effort, request_text, state, created_utc FROM pattern_run_batches ORDER BY created_utc DESC, rowid DESC LIMIT ?",
                                                    (limit,))]

    # ------------------------------------------------------------------ an investigation
    def start_investigation(self, question, context_ids, since=""):
        """The user asks a question about themself. `context_ids`: where to look; none lets the sub-agent suggest sections from their names. Prepares the first request; nothing is sent."""
        question = " ".join((question or "").split())
        if self.pref("pattern_investigate") != "1":
            raise ValueError("Turn investigations on in Settings → AI agents first.")
        if not question or len(question) > 300:
            raise ValueError("Write your question in one or two sentences.")
        if safety.danger_cue(question):                     # help first; nothing is prepared or sent
            raise ValueError(HELP_FIRST)
        reason = self.role_block_reason("sub", persistence="saved")
        if reason:
            raise ValueError(reason)
        self._drop_investigation()
        inv = self.investigation = Investigation(db.new_id(), question, self._helper_destination(), tuple(context_ids), personal_repo.clean_date(since)[0] or "")
        elig = self._investigation_eligible(inv)
        ids = [i for i in elig.allowed if not context_ids or i in self._reach(context_ids, elig)]
        ids.sort(key=lambda i: (len(elig.tree[i].path), elig.tree[i].name))
        if not ids:
            self.investigation = None
            raise ValueError("Choose at least one context to look in.")
        text, labels = px.scope_request(question, [{"id": i, "name": elig.tree[i].label, "about": elig.tree[i].description} for i in ids[:40]])
        inv.batch, inv.state = self._batch(inv.id, ids, "scope", text, labels), "scope"
        return inv

    def _investigation_eligible(self, inv):
        """A context the user picks for this question counts even if the app doesn't use it by itself. A closed one never does."""
        tree = tree_repo.nodes(self.store)
        picked = [i for i in inv.contexts if i in tree and tree[i].use != "excluded"]
        return eligible_mod.resolve(self.store, picked or ([] if any(n.use == "auto" for n in tree.values()) else [i for i, n in tree.items() if n.use != "excluded"]))

    def _reach(self, picked, elig):
        """The picked contexts (from at most five roots) with what is below them and, over accepted connections, up to two steps away."""
        roots, start = [], []
        for i in picked:
            if i not in elig.allowed:
                continue
            root = tree_repo.root_of(elig.tree, i)
            if root not in roots and len(roots) == MAX_ROOTS:
                continue
            roots += [root] if root not in roots else []
            start += [i, *(b for b in tree_repo.below(elig.tree, i) if b in elig.allowed)]
        out, edge = list(dict.fromkeys(start)), start
        if self.links_on():
            links = links_repo.listed(self.store, ("active",))
            for _ in range(MAX_HOPS):
                edge = [b for x in links for a, b in ((x["a_id"], x["b_id"]), (x["b_id"], x["a_id"])) if a in edge and b in elig.allowed and b not in out]
                out += dict.fromkeys(edge)
        return out

    def approve_investigation_step(self):
        """Sends exactly the request that is shown."""
        inv = self.investigation
        if inv is None or inv.batch is None or inv.state == "running":
            raise ValueError("Nothing is waiting for review.")
        if inv.destination != self._helper_destination():
            raise ValueError("The sub-agent changed in Settings. Start again.")
        if not self._fresh(inv.batch) or not self._still_open(inv):
            raise ValueError("Something in it changed. Start again.")
        now = db.utc_now()
        with self.store:
            self.store.execute("INSERT OR IGNORE INTO pattern_runs(id, kind, policy, state, created_utc, updated_utc) VALUES(?,'investigation',?,'done',?,?)", (inv.id, rules.POLICY, now, now))
            self._store_batches(inv, [inv.batch])
        inv.before, inv.state = inv.state, "running"
        inv.calls += 1
        self._submit(inv, [inv.batch], lambda: self._step_done(inv), lambda: self.investigation is inv)

    def _still_open(self, inv):
        elig = self._investigation_eligible(inv)
        return all(n["id"] not in elig.notes for n in inv.batch.labels.notes.values())

    def stop_investigation(self):
        if self.investigation and self.investigation.token:
            self.investigation.token.cancel()

    def _drop_investigation(self):
        inv, self.investigation = self.investigation, None
        if inv and inv.token:
            inv.token.cancel()

    def _step_done(self, inv):
        b, at = inv.batch, inv.before
        if b.state != "done":
            inv.state = at
        else:
            {"scope": self._scoped, "reconstruct": self._reconstructed, "challenge": self._challenged, "conclude": self._concluded}[at](inv, b.result)
            with self.store:                                # only the state in memory goes on from here
                self.store.execute("UPDATE pattern_run_batches SET result_json = '' WHERE op_key = ?", (b.key,))
        self.listener(self._event("pattern_progress"))

    def _scoped(self, inv, found):
        inv.scope, inv.batch, inv.state = found, None, "evidence"

    def investigate_in(self, context_ids=None, unit=None, rule=None, more=False):
        """The user agrees with the question, or changes it. Collects the occasions on this computer and prepares the request with them. `more`: up to 12,000 tokens."""
        inv = self.investigation
        if inv is None or inv.state not in ("evidence", "reconstruct", "too_little"):
            raise ValueError("Nothing is waiting for this.")
        elig = self._investigation_eligible(inv)
        ids = [i for i in (context_ids if context_ids is not None else inv.scope["sections"]) if i in elig.allowed][:MAX_CONTEXTS]
        if not ids:
            raise ValueError("Choose at least one context to look in.")
        inv.scope.update(sections=ids, unit=unit if unit is not None else inv.scope["unit"], rule=rule if rule is not None else inv.scope["rule"])
        narrowed = eligible_mod.Eligible(elig.tree, tuple(ids), elig.blocked, elig.notes, elig.overviews, elig.selected)
        events = repo.usable_events(self.store, narrowed, inv.since)
        about = repo.blank(inv.question, "", unit=inv.scope["unit"], rule=inv.scope["rule"])
        ranked = px.near(about, events, len(events))
        ranked += [e for e in reversed(events) if e not in ranked]      # the rest, latest first: an exception may use other words
        chosen, room = [], (px.MORE_TOKENS if more else px.INVESTIGATION_TOKENS) - 600
        for e in ranked:
            if px.event_size(e) <= room:
                chosen.append(e)
                room -= px.event_size(e)
        inv.events, inv.left_out, inv.more = {e["key"]: e for e in chosen}, len(ranked) - len(chosen), more
        if len(chosen) < rules.NEEDED_CASES:
            inv.batch, inv.state, inv.unknown = None, "too_little", "There are too few occasions in these contexts to compare."
            return
        text, labels = px.reconstruct_request(inv.question, inv.scope["unit"], inv.scope["rule"], sorted(chosen, key=lambda e: (e["date"], e["key"])), {i: n.label for i, n in elig.tree.items()})
        inv.batch, inv.state = self._batch(inv.id, ids, "reconstruct", text, labels), "reconstruct"

    def _reconstructed(self, inv, found):
        inv.batch, inv.alternatives, inv.asked, inv.unknown = None, found["alternatives"], found["question"], found["unknown"]
        inv.spec = repo.hydrate(self.store, found["spec"]) if found["spec"] else None
        self._comparable(inv)

    def _comparable(self, inv):
        """There must be something to compare: three known occasions, and either some without it or some that turned out differently."""
        found = rules.counts(inv.spec) if inv.spec else None
        known = found["occurred"] + found["not_occurred"] if found else 0
        varied = bool(found) and (found["not_occurred"] or rules.describe(found) == "mixed")
        if known >= rules.NEEDED_CASES and found["occurred"] and varied:
            inv.state = "table"
        else:
            inv.state = "too_little"
            inv.unknown = inv.unknown or ("Nothing in these notes can be compared." if known < rules.NEEDED_CASES else "Every occasion looks the same here, so nothing shows what makes the difference.")

    def set_investigated_case(self, key, occurred=None, remove=False):
        """The user corrects the table before any conclusion is drawn."""
        inv = self.investigation
        for c in list(inv.spec["cases"]):
            if c["key"] == key:
                if remove:
                    inv.spec["cases"].remove(c)
                elif occurred != c["occurred"]:
                    c.update(occurred=occurred, impacts=c["impacts"] if occurred == "yes" else [])
        self._comparable(inv)

    def challenge_investigation(self):
        """Prepares the request that looks for what speaks against the finding. The explanations so far are not in it."""
        inv = self.investigation
        if inv is None or inv.state != "table":
            raise ValueError("Nothing is waiting for this.")
        others = px.near(inv.spec, inv.events.values(), OTHERS)
        text, labels = px.challenge_request([(inv.id, inv.spec)], inv.events, others)
        inv.batch, inv.state = self._batch(inv.id, inv.scope["sections"], "challenge", text, labels), "challenge"

    def _challenged(self, inv, found):
        x = found.get(inv.id)
        inv.batch = None
        if x:
            px.join_cases(inv.spec, x["missing"])
            repo.hydrate(self.store, inv.spec)
            inv.exceptions, inv.verdict = x["exceptions"], x["verdict"]
            inv.alternatives = list(dict.fromkeys([*inv.alternatives, *x["alternatives"]]))[:px.ALTERNATIVES]
            inv.asked = x["question"] or inv.asked
            if x["verdict"] == "narrow":
                inv.spec["claim"] = x["narrower"]
        inv.state = "question" if inv.asked else "decide"

    def answer_investigation(self, answer, save_in=None, about=""):
        """The user's answer. Only one saved as a note (`save_in`: a context; `about`: the key of the occasion it tells of) can change what is counted: otherwise it only helps the wording."""
        inv = self.investigation
        answer = (answer or "").strip()
        if inv is None or inv.state != "question" or not answer:
            raise ValueError("Write an answer, or go on without one.")
        if safety.danger_cue(answer):
            raise ValueError(HELP_FIRST)
        note = None
        if save_in:
            with self.store:
                day = next((c["date"] for c in inv.spec["cases"] if c["key"] == about), "")
                oid = personal_repo.insert_observation(self.store, [save_in], answer, day)
                if about in inv.events:
                    entity_repo.join_event(self.store, oid, inv.events[about]["notes"][0]["id"])
            inv.note_id = oid
            o = personal_repo.observation(self.store, oid)
            note = {"id": oid, "version": o["version"], "text": o["text"], "date": o["event_date"] or "", "told": oid}
        text, labels = px.conclude_request(inv.question, inv.spec, inv.events, [e["text"] for e in inv.exceptions], inv.alternatives, inv.asked, answer, note)
        inv.batch, inv.state = self._batch(inv.id, inv.scope["sections"], "conclude", text, labels), "conclude"

    def skip_investigation_question(self):
        self.investigation.state = "decide"

    def _concluded(self, inv, found):
        inv.batch, inv.result, inv.state = None, found, "decide"
        for key, changes in found["cases"]:
            c = next((c for c in inv.spec["cases"] if c["key"] == key), None)
            if c and inv.note_id:
                sides = {(i["dimension"], i["horizon"]) for i in changes["impacts"]}
                c["impacts"] = [i for i in c["impacts"] if (i["dimension"], i["horizon"]) not in sides] + changes["impacts"]     # the user's own later word stands
                c["occurred"] = changes["occurred"] if changes["occurred"] != "unknown" else c["occurred"]
                c["evidence"].append({"id": inv.note_id, "role": "correction"})
        repo.hydrate(self.store, inv.spec)
        inv.spec.update({k: found[k] for k in ("claim", "title") if found[k] and len(found[k]) <= (repo.TITLE_CHARS if k == "title" else repo.CLAIM_CHARS)})

    def decide_investigation(self, decision, claim=None, contexts=None):
        """agree, partly, narrow (with `claim` or `contexts`), disagree, explore (look again) or discard. Returns the ID of a saved pattern, or None."""
        inv = self.investigation
        if inv is not None and decision == "discard":
            self._drop_investigation()
            return None
        if inv is None or inv.state not in ("decide", "question", "table", "too_little"):
            raise ValueError("There is nothing to decide yet.")
        if decision == "explore":
            inv.batch, inv.state = None, "evidence"
            return None
        if inv.spec is None or inv.state != "decide":
            raise ValueError("Let a second reading look for exceptions first.")
        spec = {**inv.spec, "claim": claim or inv.spec["claim"]}
        if contexts is not None:
            spec["contexts"] = [c for c in spec["contexts"] if c["id"] in contexts]
            spec["cases"] = [c for c in spec["cases"] if any(set(contexts) & set(e["context_ids"]) for e in c["evidence"])]
        spec["components"] = spec["components"] + [{"kind": "exception", "text": e["text"], "status": "confirmed", "sources": e["sources"]} for e in inv.exceptions]
        with self.store:
            if decision == "disagree":
                repo.suppress(self.store, spec)
                pid = None
            else:
                for c in spec["cases"]:
                    for e in c["evidence"]:
                        o = personal_repo.observation(self.store, e["id"])
                        if o is None or o["version"] != e["version"]:
                            raise ValueError("A note it rests on changed. Look again before you save it.")
                pid = repo.create(self.store, spec, "supported", reason=f"your question: {inv.question}"[:200])
                repo.decide(self.store, pid, "agree" if decision == "agree" else "partly")
        self._drop_investigation()
        return pid

    def pattern_contexts(self):
        """[(context, its place in the tree, whether a review reads it by itself)] for the pages."""
        elig = self._review_eligible(())
        return [(c, elig.tree[c["id"]].label if c["id"] in elig.tree else c["name"], c["id"] in elig.allowed) for c in contexts_repo.list_contexts(self.store) if c["id"] in elig.tree
                and elig.tree[c["id"]].use != "excluded"]
