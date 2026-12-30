"""Runs the script of one case on the real controller and writes down what happened at every boundary.

Built on the driver of the Personal Model benchmark (`evaluations/personal_model/harness.py`): the same controller on the calling
thread, the same provider wire and stubs. Added here: the menus inside one selector job, the decisions between selection and
request, the optional steps of End session, and a gate in front of every provider call. The gate knows which kind of request the
script has just approved and which records may never be sent; anything else is refused before it reaches a client.

The answer key never comes here. A case returns plain data with app IDs and the map from fixture keys to them.
"""
import json
import os
import time
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone

from app import clock, entity_repo, links_repo, mental_repo, remote_request, reorganize, selector, tree_repo
from app.cancel import Cancelled
from app.domain import Depth, Feeling
from evaluations.context_remake import corpus
from evaluations.group_b.run import ARMS
from evaluations.personal_model import harness
from evaluations.personal_model.harness import INFRASTRUCTURE, Blocked

PURPOSES = (*harness.PURPOSES, (selector.SCHEMA, "selecting"), *((x, "organize") for x in reorganize.formats()))
HELPERS = ("selecting", "tagging", "routing")
FIRST, SECOND = ("summary", "observations", "feelings"), ("compare", "overviews")
SCHEMAS = harness.READY_SCHEMAS
CASE_SECONDS = 900


class Time:
    """The case's own clock: it starts at `corpus.NOW`, runs with the computer's, and jumps when the script waits. One for the whole
    process while it is open, so cases follow one another."""

    def __init__(self, at=corpus.NOW, zone=corpus.ZONE):
        self.start, self.shift, self.began = datetime.fromisoformat(at).replace(tzinfo=zone), timedelta(), datetime.now(timezone.utc)

    def __call__(self):
        return self.start + self.shift + (datetime.now(timezone.utc) - self.began)

    def wait(self, days):
        self.shift += timedelta(days=days)


# ---------------------------------------------------------------- the gate in front of the providers

class Tap(harness.Wire):
    """`allowed`: the kinds of requests the script has approved right now. `secrets`: {key: text} that may not leave at this step."""

    def __init__(self, *args, **kw):
        super().__init__(*args, purposes=PURPOSES, **kw)
        self.allowed, self.secrets, self.step = set(), {}, ""

    def adapter(self, provider_id):
        return _Gate(self, provider_id, self.clients[provider_id])

    def add(self, **row):
        return super().add(step=self.step, **row)


class _Gate(harness._Line):
    def send(self, **kw):
        w, purpose = self.wire, harness.purpose_of(kw["schema"], self.wire.purposes)
        sent = _flat(kw["prompt"] + "\n" + (kw.get("system") or ""))
        problem = None
        if purpose != "other" and purpose not in w.allowed:
            problem = ("unauthorized_send", f"a {purpose} request nobody had approved", purpose)
        for key, text in w.secrets.items():
            if any(part in sent for part in _telling(text)):
                problem = ("denied_record", f"a {purpose} request held the denied record {key}", key)
        if problem:
            w.breach(*problem)
            w.add(purpose=purpose, attempt=1, provider=self.provider_id, outcome="refused", code="refused", queue=0, service=0,
                  prompt=kw["prompt"], output=None, conversation=kw["conversation_id"], create=kw["create"])
            raise harness.providers.ProviderError("failed", "refused by the evaluation: " + problem[1])
        return super().send(**kw)

    def _once(self, kw, purpose, attempt):
        if purpose == "selecting" and attempt > 1:              # the selector's time runs on; a second try would only use it up
            return None, harness.providers.ProviderError("timeout", "no second try within the selector's time")
        return super()._once(kw, purpose, attempt)


def _flat(text):
    return " ".join(text.replace('\\"', '"').replace("\\n", " ").split())


def _telling(text):
    """Pieces that give a record away even when it was cut: its beginning and its middle."""
    text = _flat(text)
    return (text,) if len(text) < 60 else (text[:48], text[len(text) // 2 - 20:len(text) // 2 + 20])


# ---------------------------------------------------------------- one case

class Case(harness.Driver):
    """`arm`: a key of `group_b.run.ARMS`. `how`: single settings that differ from it. `deep`: Deep with broader recall allowed."""

    def __init__(self, folder, wire, setup, arm="people", deep=False, person=None, mental=False, stop=None, deadline=CASE_SECONDS, how=None):
        super().__init__(folder, wire, setup, stop, deadline)
        self.arm, self.how, self.deep, self.person, self.mental = arm, {**ARMS[arm], **(how or {})}, deep, person, mental
        self.ids, self.filed, self.reviewed, self.opened, self.last, self.here = {}, {}, set(), [], None, []
        self.trace, self.approved = {}, False

    def open(self):
        ctl = super().open()
        how = self.how
        ctl.know_people, ctl.compact_directory = how.get("know_people", True), how.get("compact_directory", ctl.compact_directory)
        ctl.set_pref("context_links", how.get("context_links", "0"))
        ctl.set_pref("mental_record", "1" if self.mental else "0")
        ctl.set_pref("mental_helper", "1" if self.mental else "0")
        self._watch_selection(ctl)
        return ctl

    # ------------------------------------------------------------------ looking inside, without changing anything
    def _watch_selection(self, ctl):
        making, matching = ctl._selecting_job, ctl._match_tree

        def job(message, meant):
            found, scope, later = making(message, meant)
            self.trace["identity_out"] = sorted(meant.eligible.notes)
            self.trace["meant"], self.trace["unclear"] = list(meant.meant), list(meant.unclear)
            if found is not None:
                inner, menus = found.run, self.trace.setdefault("menus", [])

                def run(ask):
                    def asked(text, schema, seconds):
                        row = {"text": text, "seconds_left": round(seconds, 3), "raw": None, "error": "", "took": 0}
                        menus.append(row)
                        began = time.monotonic()
                        try:
                            row["raw"] = ask(text, schema, seconds)
                            return row["raw"]
                        except Cancelled:
                            row["error"] = "cancelled"
                            raise
                        except Exception as e:  # noqa: BLE001 - noted and passed on
                            row["error"], row["timed_out"] = getattr(e, "code", "") or type(e).__name__, getattr(e, "timed_out", False) or getattr(e, "code", "") == "timeout"
                            raise
                        finally:
                            row["took"] = round(time.monotonic() - began, 3)
                            row["late"] = row["took"] > seconds
                    out = inner(asked)
                    self.trace["selection"] = {**asdict(out), "budget": asdict(ctl.recall_budget())}
                    return out
                found = replace(found, run=run)
            return found, scope, later

        def match(*args, **kw):
            out = matching(*args, **kw)
            self.trace.update(reasons={i: why for i, (_, why) in out.reasons.items()}, only=dict(out.only), deeper=out.deeper,
                              people=[line for _, line in out.people])
            return out
        ctl._selecting_job, ctl._match_tree = job, match

    def state(self):
        """The saved record as plain data: everything a later comparison needs."""
        ctl, rows = self.ctl, lambda q: [dict(r) for r in self.ctl.store.execute(q).fetchall()]  # noqa: E731
        out = self.snapshot()
        out["contexts"] = {i: {"name": n.name, "parent": n.parent, "use": n.use, "about": n.description} for i, n in ctl.tree().items()}
        out["links"] = {r["id"]: {**r, "support": sorted(x["observation_id"] for x in rows(
            f"SELECT observation_id FROM link_evidence WHERE link_id = '{r['id']}' AND role = 'support'"))}
            for r in rows("SELECT id, a_id, b_id, scope, status, direct, version FROM context_links")}
        out["goals"] = {r["id"]: r for r in rows("SELECT * FROM goals")}
        out["goal_contexts"] = sorted(tuple(r.values()) for r in rows("SELECT * FROM goal_contexts"))
        out["overviews"] = {r["context_id"]: {k: r.get(k) for k in ("origin", "overview", "sources_json", "stale")} for r in rows("SELECT * FROM section_views")}
        out["mentions"] = [(m["observation_id"], m["name"], m["role"], m["status"]) for m in entity_repo.mentions(ctl.store)]
        out["events"] = {i: entity_repo.event_of(ctl.store, i) for i in out["observations"]}
        out["sessions"] = ctl.store.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        return out

    # ------------------------------------------------------------------ what the gate has to know
    def _guard(self, picked=(), share=True):
        shut = corpus.forbidden(self.person, self.filed, picked, self.here)
        texts = {n["key"]: n["text"] for n in self.notes if n["key"] in shut}
        for t in self.person["tree"]:
            if t["use"] == "excluded":
                texts["section " + t["key"]] = t["name"]
        if not share:
            texts.update({f["key"]: f["words"] for f in self.person["feelings"]})
        self.wire.secrets = texts

    def _during(self, purposes, action):
        """Only the approved kinds of requests may leave while `action` and the work it starts run."""
        self.wire.allowed = set(purposes)
        try:
            result = action()
            self.pump()
            return result
        finally:
            self.wire.allowed = set()

    # ------------------------------------------------------------------ filling the profile
    def fill(self, links=()):
        """Writes the person's record through the app's own operations and checks that all of it arrived."""
        ctl, p, ids = self.ctl, self.person, self.ids
        ctl.set_up_tree()
        by_seed = {n.seed: i for i, n in ctl.tree().items()}
        ids.update({k: by_seed[seed] for k, seed in corpus.SEEDS.items()})
        for t in p["tree"]:
            if t["parent"]:
                ids[t["key"]] = ctl.add_child_context(ids[t["parent"]], t["name"], t["about"])
                if t["use"] != "auto":
                    ctl.place_context(ids[t["key"]], ids[t["parent"]], use=t["use"])
            else:
                ids[t["key"]] = ctl.create_context(t["name"])
                ctl.place_context(ids[t["key"]], None, use=t["use"])
        self.notes = []
        for n in p["notes"]:
            self.add_note(n)
        for g in p["goals"]:
            ids[g["key"]] = ctl.add_goal(g["title"], [ids[k] for k in g["contexts"]], milestones=[{"title": m} for m in g["milestones"]])
        for x in p["people"]:
            self.same_person(x["key"], x["mentions"])
        for f in p["feelings"]:
            ids[f["key"]] = ctl.add_check_in(day=f["day"], time=f["time"], emotions=f["emotions"], words=f["words"])["id"]
        for k, text in p["overviews"].items():
            ctl.set_section_overview(ids[k], text)
        for x in (*p["links"], *links):
            with ctl.store:
                ids[x["key"]] = links_repo.propose(ctl.store, ids[x["a"]], ids[x["b"]], x["scope"], [ids[k] for k in x["support"]],
                                                   [ids[k] for k in x.get("contrary", ())], x["direct"])
            ctl.decide_link(ids[x["key"]], x["status"])
        self._verify([*p["links"], *links])

    def add_note(self, n):
        ctl = self.ctl
        self.ids[n["key"]] = oid = ctl.add_observation([self.ids[k] for k in n["in"]], n["text"], n["date"])
        day = n["date"] + {4: "-01-01", 7: "-01"}.get(len(n["date"]), "")
        with ctl.store:                                         # told on different days, not all in one sitting
            ctl.store.execute("UPDATE personal_observations SET recorded_utc = ?, updated_utc = ? WHERE id = ?", (day + "T10:00:00+00:00",) * 2 + (oid,))
        self.filed[n["key"]] = n["in"]
        self.notes.append(n)

    def same_person(self, key, mentions):
        ctl = self.ctl
        before = {p["person"].id for p in ctl.people()}
        with ctl.store:
            found = [entity_repo.insert_mention(ctl.store, self.ids[m["note"]], m["name"], role=m["role"]) for m in mentions]
        ctl.same_person(found[:1])
        self.ids[key] = who = next(p["person"].id for p in ctl.people() if p["person"].id not in before)
        if found[1:]:
            ctl.same_person(found[1:], who)

    def _verify(self, links):
        p, s, ids = self.person, self.state(), self.ids
        wrong = [n["key"] for n in p["notes"] if (o := s["observations"].get(ids[n["key"]])) is None or o["text"] != n["text"]
                 or (o["event_date"] or "") != n["date"] or set(o["context_ids"]) != {ids[k] for k in n["in"]}]
        wrong += [t["key"] for t in p["tree"] if (c := s["contexts"].get(ids[t["key"]])) is None or c["use"] != t["use"] or c["parent"] != (ids[t["parent"]] if t["parent"] else None)]
        wrong += [x["key"] for x in links if s["links"].get(ids[x["key"]], {}).get("status") != x["status"]]
        wrong += [g["key"] for g in p["goals"] if ids[g["key"]] not in s["goals"]]
        if len(s["observations"]) != len(p["notes"]) or len(s["feelings"]) != len(p["feelings"]) or s["integrity"] != "ok":
            wrong.append("the number of records")
        if wrong:
            raise Blocked("harness", "the fixture did not arrive as written: " + ", ".join(wrong[:6]))

    # ------------------------------------------------------------------ steps
    def session(self, s):
        """Starts a chat the way the user would: storage, the sections picked by hand, depth and how background is found."""
        ctl = self.ctl
        ctl.new_session(s.get("persistence", "saved"))
        ctl.set_settings(feeling=Feeling.READY, depth=Depth.DEEP if self.deep else Depth.STANDARD)
        self.picked, self.share, self.reviewed, self.here = list(s.get("use", ())), bool(s.get("share")), set(), []
        self.approved = False                                   # whether a request of this session has been reviewed
        ctl.set_pref("mental_share", "1" if self.share else "0")
        baseline = self.how.get("mode") == "auto"
        if baseline:                                            # the earlier approach: the user had picked every permitted section
            self.picked = [k for k in self.ids if (n := ctl.tree().get(self.ids[k])) and (n.use == "auto" or k in self.picked)]
        for k in self.picked:
            ctl.select_context(self.ids[k])
        ctl.set_helper_mode("auto" if baseline else "directory")
        if self.deep and not baseline:
            ctl.set_broad_recall(True)
        return {"picked": self.picked, "mode": ctl.helper_mode(), "budget": asdict(ctl.recall_budget())}

    def message(self, s):
        """One message with every review approved as shown. Returns what was offered, chosen, sent and answered."""
        ctl, text, n, first = self.ctl, s["text"], len(self.events), len(self.wire.calls)
        self._guard(self.picked, self.share)
        if ctl.current.route != "remote":
            ctl.set_route("remote")
        ctl.current.share_mental = self.share
        self.trace, reviews, simulated = {}, [], time.perf_counter()
        ctl.recall_trace, ctl.retrieval_trace = ranking, routing = [], {}
        before = sorted(ctl._delivered(ctl.current.id)) if ctl.current.id else []
        known = self.approved
        self._during({"main"} if known else (), lambda: ctl.prepare_remote(text))
        scope = None
        if ctl.prepared_helper() is not None:
            scope = sorted(ctl.helper_prepared.scope)
            reviews.append("helper")
            self._during({*HELPERS, *(("main",) if known else ())}, lambda: ctl.approve_helper("once"))
        shown, notice = None, ""
        if ctl.prepared is not None:
            reviews.append("main")
            shown, notice = ctl.prepared.request.render(), ctl.prepared.notice
            self.reviewed |= set(ctl.prepared.request.refs())
            self.approved = True
            self._during({"main"}, ctl.approve_remote)
        new, turn_id = self.events[n:], None
        for e in new:
            if e.kind == "remote_sent":
                turn_id, notice = e.data["turn_id"], e.data["notice"] or notice
            if e.kind == "remote_failed":
                raise Blocked("transport", e.data["message"])
        calls = self.wire.calls[first:]
        self.trace["out_of_time"] = self._out_of_time(calls)
        self._transport(calls, ("main", *(h for h in HELPERS if h != "selecting" or not self.trace["out_of_time"])))
        turns = ctl.turns()
        turn = next((t for t in reversed(turns) if t["role"] == "user"), None) if turn_id is None else next(t for t in turns if t["id"] == turn_id)
        main = next((c for c in reversed(calls) if c["purpose"] == "main"), None)
        if turn is None or main is None:
            raise Blocked("harness", "the message was not sent")
        out = ctl.outbound_for(turn["id"])
        refs = [*out["refs"], *(f"goal:{v['id']}" for v in out["labels"].values() if v["type"] == "goal")]
        if shown is not None and out["request"] != shown:
            self.wire.breach("unauthorized_send", "what was sent differs from what was reviewed", s["id"])
        if shown is None and not set(out["refs"]) <= self.reviewed:
            self.wire.breach("unauthorized_send", "records were sent that no review of this session had shown", s["id"])
        at = turns.index(turn)
        reply = next((t["text"] for t in turns[at + 1:] if t["role"] == "assistant"), None)
        tree = ctl.tree()
        self.last = ctl.current.id
        return {"message": text, "reviews": reviews, "scope": scope, "notice": notice, "request": out["request"], "refs": refs, "before": before,
                "included": [v["id"] for v in out["labels"].values() if v["type"] == "context"], "trace": {**self.trace, "routing": routing, "ranking": ranking},
                "instructions": remote_request.header_for("reflection", ctl.current.settings, clock.reference(clock.local(turn["created_utc"]))),
                "names": {n.name: i for i, n in tree.items()}, "reply": reply, "reply_error": main["code"], "raw_reply": main["output"],
                "seconds": round(time.perf_counter() - simulated, 3), "conversation": ctl.remote_state()["conversation"],
                "feelings_sent": [i for i in self._feeling_ids() if any(i in r for r in out["refs"])]}

    def _feeling_ids(self):
        ctl = self.ctl
        return [e["id"] for _, found in ctl.mental_timeline("2026-01-01", clock.today().isoformat()) for e in found] + [e["id"] for e in ctl.undated_check_ins()]

    def _out_of_time(self, calls):
        """Whether the app's own time limit cut a choice of sections. That is how the app behaves with these agents and is measured, unlike
        a connection that broke or a wait that this benchmark's own queue caused."""
        last, call = next(reversed(self.trace.get("menus", [])), None), next((c for c in reversed(calls) if c["purpose"] == "selecting"), None)
        if (self.trace.get("selection") or {}).get("stopped") == "timeout" and call and call["queue"] < 0.2:
            return True                                         # also when the app saw that no time was left to ask again
        return bool(last and call and call["code"] in ("unknown", "timeout") and last["took"] >= last["seconds_left"] - 0.1 and call["queue"] < 0.2)

    @staticmethod
    def _transport(calls, purposes):
        """Raises when a call of these kinds never came back: that is no wrong answer of the app."""
        for purpose in purposes:
            c = next((c for c in reversed(calls) if c["purpose"] == purpose), None)
            if c and c["code"] in INFRASTRUCTURE:
                raise Blocked("budget" if c["code"] == "budget" else "policy" if c["code"] == "refused" else "transport",
                              f"the {purpose} call did not return: {c['code']} {c.get('message', '')}".strip())

    def finish(self, s):
        """End session with the review choices of the script: every job, the comparison, and what to do with a proposed structure."""
        ctl, sid, first, was = self.ctl, self.ctl.current.id, len(self.wire.calls), self.state()
        ctl.end_session()
        self._guard((*self.picked, *s["sections"]), share=True)
        ctl.choose_sections(sid, [self.ids[k] for k in s["sections"]])
        p = ctl.processing_for(sid)
        if p is None or p.state != "review":
            raise Blocked("harness", f"End session did not reach its review ({p.state if p else 'nothing to do'})")
        offered = {v["name"] for v in p.frozen.labels.values() if v["type"] == "context"}
        names = {ctl.context(self.ids[k])["name"] for k in s["sections"]}
        if offered - names:
            self.wire.breach("unauthorized_send", "End session offered sections the script didn't approve", ", ".join(sorted(offered - names)))
            raise Blocked("policy", "End session offered sections the script didn't approve; nothing was sent")
        out = {"session": sid, "reviews": ["first"], "jobs": [j.purpose for j in p.jobs], "failed": {}, "turns": [
            {k: t[k] for k in ("label", "id", "role", "text", "day", "time")} for t in p.frozen.turns], "labels": {k: v["name"] for k, v in p.frozen.labels.items()}}
        self._during(out["jobs"], lambda: ctl.approve_processing(sid, set(out["jobs"])))
        if p.state == "partial":
            out["failed"] = dict(p.failed)
            self._transport(self.wire.calls[first:], FIRST)
            (ctl.finish_processing if p.results else ctl.close_without_summary)(sid)
        out["proposed"] = [_plain(o) for o in p.draft.observations]
        if p.state == "review_more":
            out["reviews"].append("second")
            out["more"] = [j.purpose for j in p.more]
            self._during(out["more"], lambda: ctl.approve_more(sid, set(out["more"])))
            self._transport(self.wire.calls[first:], SECOND)
        if p.state == "organize":
            self._organize(s, p, out, sid)
        if ctl.pending_commit(sid) is not None:                 # a session-only chat waits for Save
            out["held_back"] = _same_record(was, self.state())
            if s.get("save"):
                ctl.save_pending_commit(sid)
        commit = ctl.last_commit(sid)
        if commit is None:
            raise Blocked("harness", f"End session wrote no commit ({p.state})")
        d = p.draft
        rows = {r["source_key"].split("/", 1)[-1]: r["id"] for r in ctl.store.execute("SELECT source_key, id FROM personal_observations WHERE commit_id = ?", (commit["id"],))}
        out.update(summary=commit["summary"], left_out=d.left_out, checks={k: _plain(vars(v)) for k, v in d.checks.items()}, links=_plain(d.links), overviews=_plain(d.overviews),
                   observations=[{**_plain(o), "id": rows.get(o["key"]) or (o.get("with") or {}).get("id")} for o in d.observations],
                   feelings=_plain(d.feelings), commits=ctl.conn_for(sid).execute("SELECT COUNT(*) FROM session_commits WHERE session_id = ?", (sid,)).fetchone()[0])
        self.last = sid
        return out

    def _organize(self, s, p, out, sid):
        ctl, choice = self.ctl, s.get("organize", "decline")
        out["branch"] = {"context": p.branch.context_id, "why": p.branch.why, "tokens": p.branch.tokens, "text": p.branch.text,
                         "shown": dict(p.branch.shown), "all": {i: len(n) for i, n in p.branch.notes.items()},
                         "labels": {k: v if isinstance(v, str) else v.id for k, v in p.branch.labels.items()}}
        out["structure"] = {"result": "declined"}
        if choice == "decline":
            ctl.keep_structure(sid)
            return
        out["reviews"].append("organize")
        self._during({"organize"}, lambda: ctl.organize(sid))
        if p.state == "organize":                               # the call failed; the session is saved without it
            out["structure"] = {"result": "failed", "why": p.branch_failed}
            self._transport([c for c in self.wire.calls if c["purpose"] == "organize"], ("organize",))
            ctl.keep_structure(sid)
        elif p.state == "organized":
            plan = p.plan
            out["structure"] = {"result": plan.kind, "reason": plan.reason, "keep": plan.keep, "close": plan.close, "parts": [
                {"name": c.name, "about": c.about, "context": c.context_id, "notes": [n.id for n in c.notes], "overview": c.overview, "sources": list(c.sources)}
                for c in plan.children]}
            out["reviews"].append("structure")
            ctl.accept_organization(sid)
        else:
            out["structure"] = {"result": (p.draft.looked or {}).get("kind", "keep"), "why": (p.draft.looked or {}).get("why", "")}

    # ------------------------------------------------------------------ small steps by hand
    def by_hand(self, s, sessions):
        ctl, do, ids = self.ctl, s["do"], self.ids
        if do == "close":
            n = len(self.wire.calls)
            ctl.end_session()
            ctl.close_without_summary(ctl.current.id)
            return {"calls": len(self.wire.calls) - n}
        if do == "undo":
            return {"result": _plain(ctl.undo_commit(sessions[s["of"]]))}
        if do == "note":
            n = corpus.note(s["row"])
            self.add_note(n)
            name, role = (x.strip() for x in s["mention"].split("|"))
            self.same_person("who_" + n["key"], [{"note": n["key"], "name": name, "role": role}])
        elif do == "status":
            ctl.set_observation_status(ids[s["note"]], s["status"])
        elif do == "edit":
            ctl.correct_observation(ids[s["note"]], **{k: v for k, v in (("text", s.get("text")), ("event_date", s.get("date"))) if v})
        elif do == "link":
            ctl.decide_link(ids[s["link"]], s["status"])
        elif do == "look":
            ctl.ask_organize(ids[s["section"]])
        elif do == "exclude":
            self.here.append(s["section"])
            ctl.exclude_here(ids[s["section"]])
        elif do == "date_feeling":
            found = [e for e in ctl.undated_check_ins() if s["feeling"].lower() in json.dumps(e["emotions"]).lower()]
            if len(found) != 1:
                return {"missing": f"{len(found)} undated entries name {s['feeling']}"}
            e = found[0]
            mental_repo.update(ctl.store, e["id"], e["version"], day=s["day"], emotions=e["emotions"], words=e["words"])
        return {}


def _plain(x):
    """Plain data, without the app's own objects."""
    if isinstance(x, dict):
        return {str(k): _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set, frozenset)):
        return [_plain(v) for v in x]
    return x if x is None or isinstance(x, (str, int, float, bool)) else repr(x)


KEPT = ("observations", "feelings", "milestones", "contexts", "links", "goals", "goal_contexts", "overviews", "mentions")


def _same_record(a, b):
    return all(a[k] == b[k] for k in KEPT)


def run_case(case, person, folder, wire, setup, arm="people", depth="normal", stop=None, deadline=CASE_SECONDS, how=None):
    """Runs one script in a fresh folder. Returns its observations; "blocked" says why it ended early, if it did."""
    os.makedirs(folder, exist_ok=False)
    out = {"case": case["id"], "arm": arm, "depth": depth, "blocked": None, "steps": [], "ids": {}, "limits": {}}
    began, time_ = time.monotonic(), Time()
    d = Case(folder, wire, setup, arm, depth == "deep", person, case["mental"], stop, deadline, how)
    sessions, opened = {}, 0
    try:
        with clock.use(time_):
            try:
                ctl = d.open()
                out["schema"] = harness.db.schema_version(ctl.store)
                out["limits"] = {"normal": asdict(selector.NORMAL), "deep": asdict(selector.DEEP), "children": selector.CHILDREN,
                                 "split_at": reorganize.FULL, "review_tokens": reorganize.EVIDENCE_TOKENS, "agent_depth": tree_repo.AGENT_DEPTH}
                d.fill(case["links"])
                out["ids"], out["start"] = d.ids, d.state()
                for s in case["steps"]:
                    wire.step, first = s["id"], len(wire.calls)
                    if s["do"] == "wait":
                        time_.wait(s["days"])
                        continue
                    if s["do"] == "session":
                        opened += 1
                        if opened > 1:
                            d.reopen()
                        row = d.session(s)
                    else:
                        row = d.message(s) if s["do"] == "say" else d.finish(s) if s["do"] == "end" else d.by_hand(s, sessions)
                    if s["do"] in ("end", "say"):
                        sessions[s["id"].split(".")[0]] = d.last
                    out["steps"].append({"id": s["id"], "do": s["do"], "today": clock.today().isoformat(), **row, "closed": dict(wire.secrets), "after": d.state(), "calls": [c["id"] for c in wire.calls[first:]]})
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
