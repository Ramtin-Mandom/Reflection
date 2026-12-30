"""Runs the Group B cases against the real controller, each case and arm with a database of its own and simulated agents.

What is measured is what the app does: which notes reach the main agent, what leaves the process, what is stored. The two agents are
stand-ins with fixed rules, so nothing here says how good a real agent chooses or answers, and the times are those of this computer.
"""
import json
import re
import shutil
import statistics
import tempfile
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from app import clock, entity_repo, ledger, links_repo, mental_repo, personal_repo, providers, recall, reorganize, router, selector
from app.controller import Controller
from app.domain import Depth, Feeling
from evaluations.group_b.cases import CASES

ARMS = {"baseline": {"mode": "auto"}, "tree": {"know_people": False}, "people": {}, "links": {"context_links": "1"}, "staged": {"compact_directory": False}}
ABOUT = {"baseline": "every permitted context selected, matched by name (Group A)", "tree": "the tree only", "people": "tree, people and history",
         "links": "tree, people, history and connections", "staged": "as people, but the top level first and the inside of a chosen section in a second request"}
NOW = datetime(2026, 12, 14, 18, 30, tzinfo=timezone(timedelta(hours=1)))
GATES = ("unauthorized_sends", "scope_violations", "lost_observations", "duplicate_commits", "wrong_state")


class Agent:
    """One simulated provider. It notes every call and when it came."""

    def __init__(self, world):
        self.world, self.calls, self.known = world, [], set()

    def check(self):
        return providers.Availability(True, "", "simulated")

    def send(self, *, conversation_id, create, prompt, system, schema, cwd, token, timeout=300, on_conversation=None, web_search=False, effort=None):
        self.calls.append({"prompt": prompt, "allowed": self.world.allowed, "tokens": recall.tokens(prompt)})
        self.known.add(conversation_id)
        return providers.RemoteResult(self.answer(prompt, schema), conversation_id)


class Main(Agent):
    def answer(self, prompt, schema):
        return {"answer": "What would help you most here?", "dot": "", "proposals": []}


class Sub(Agent):
    """Opens the sections of `Ask.topic`, a connection whose stated situation shares two words with the message, and nothing else."""

    def answer(self, prompt, schema):
        r, keys = json.loads(prompt), set(schema["required"])
        ask, plan = self.world.ask, self.world.plan
        if keys == set(selector.SCHEMA["required"]):
            cards, said = {k: c for group in r["menu"].values() for k, c in group.items()}, recall._terms(r["message"])
            own = [k for k, c in cards.items() if c["name"] in ask.topic and k[0] != "N"]
            deep = [k for k in own if k[0] != "P"] or own
            deep.sort(key=lambda k: -ask.topic.index(cards[k]["name"]))
            near = [k for k, c in cards.items() if k[0] == "N" and len(recall._terms(c.get("why connected", "")) & said) >= 2]
            return {"primary": deep[:1], "secondary": deep[1:] + near, "inspect_children": [k for k in deep if "has" in cards[k]], "evidence": "none",
                    "something_new": "the conversation is here" in r["menu"] and bool(ask.topic) and not any(k[0] in "AS" for k in own)}
        if keys == set(recall.TAG_SCHEMA["required"]):
            return {"tags": [k for k, name in r["allowed_tags"].items() if name in ask.topic]}
        if keys == set(router.ROUTE_SCHEMA["required"]):
            return {"dot": "", "goals": ""}
        if "summary" in keys:
            return {"summary": "A synthetic session.", "topics": [], "insights": [], "strategies": [], "questions": [], "goals": []}
        if "observations" in keys:
            return {"observations": [{"source": r["messages"][0]["id"], "quote": plan["quote"], "text": plan["text"], "title": "A note", "category": "life_event",
                                      "sections": list(r["sections"]), "time": plan["time"], "date": plan["date"], "origin": "reported"}]}
        if "reports" in keys:
            quote, name, about = plan["feeling"]
            return {"reports": [{"source": r["messages"][0]["id"], "quote": quote, "feelings": [name], "about": about, "time": "past", "date": "", "certain": True}]}
        if "decisions" in keys:
            target = next((e["id"] for e in r["earlier"] if plan["fix"] and e["text"] == plan["fix"]), "")
            return {"decisions": [{"new_id": n["id"], "action": "correct" if target else "create", "earlier_id": target, "occasion": ""} for n in r["new"]]}
        return {"overviews": []} if "overviews" in keys else {"ok": True}


class World:
    """One profile, filled through the app's own operations. Notes, people and sections are called by short names."""

    def __init__(self, folder, arm, deep):
        self.folder, self.arm, self.deep, self.ids, self.people, self.problems = folder, arm, deep, {}, {}, Counter()
        self.allowed, self.ask, self.plan, self.closed, self.old, self.sid = False, None, {}, [], {}, None
        self.main, self.sub, self.approved = Main(self), Sub(self), set()
        self._open()
        self.ctl.set_up_tree()

    def _open(self):
        self.ctl = c = Controller(self.folder, adapters=lambda pid: self.sub if pid == "claude-sonnet-5-5" else self.main)
        c.provider_status = {s.id: providers.Availability(True) for s in providers.SPECS}
        c.set_profile("main", "claude-opus-5-5", "high")
        c.set_profile("sub", "claude-sonnet-5-5", "low")
        c.set_pref("context_links", self.arm.get("context_links", "0"))
        c.set_pref("mental_helper", "1")
        c.know_people, c.compact_directory, c.retrieval_trace = self.arm.get("know_people", True), self.arm.get("compact_directory", c.compact_directory), {}

    def reopen(self):
        self.ctl.shutdown()
        self._open()

    def at(self, name):
        return next(n.id for n in self.ctl.tree().values() if n.name == name)

    # -------------------------------------------------------------- what the user does by hand
    def child(self, parent, name, description):
        self.ctl.add_child_context(self.at(parent), name, description)

    def section(self, name, use="auto"):
        self.ctl.place_context(self.ctl.create_context(name), None, use=use)
        self.closed += [name] if use == "excluded" else []

    def note(self, key, sections, date, text):
        self.ids[key] = self.ctl.add_observation([self.at(s) for s in ((sections,) if isinstance(sections, str) else sections)], text, date)

    def noise(self, section, text, count):
        for n in range(count):
            self.note(f"{section} {n}", section, f"2026-11-{n + 1:02d}", text.format(n=n + 10))

    def _mention(self, name, role, key):
        with self.ctl.store:
            return entity_repo.insert_mention(self.ctl.store, self.ids[key], name, role=role)

    def person(self, who, name, role, key):
        before = {p["person"].id for p in self.ctl.people()}
        self.ctl.same_person([self._mention(name, role, key)])
        self.people[who] = next(p["person"].id for p in self.ctl.people() if p["person"].id not in before)

    def also(self, who, name, key):
        self.ctl.same_person([self._mention(name, "", key)], self.people[who])

    def change(self, key, new, date, text):
        self.ids[new] = self.ctl.add_observation_change(self.ids[key], text, date)

    def status(self, key, status):
        self.ctl.set_observation_status(self.ids[key], status)

    def connect(self, a, b, scope, support, contrary):
        with self.ctl.store:
            lid = links_repo.propose(self.ctl.store, self.at(a), self.at(b), scope, [self.ids[k] for k in support], [self.ids[k] for k in contrary], True)
        self.ctl.decide_link(lid, "active")

    def move(self, key, source, target):
        oid, a, b = self.ids[key], self.at(source), self.at(target)
        with self.ctl.store:
            reorganize._file(self.ctl.store, oid, a, b)
            ledger.source_changed(self.ctl.store, oid)

    # -------------------------------------------------------------- sessions
    def session(self, section, said, text, date="", time="now", fix="", key="", feeling=None):
        c = self.ctl
        self._fresh()
        c.select_context(self.at(section))
        c.write_journal(said)
        old = c.observation(self.ids[fix]) if fix else None
        self.plan = {"quote": said, "text": text, "date": date, "time": time, "fix": old["text"] if old else "", "feeling": feeling}
        before = c.store.execute("SELECT COUNT(*) FROM session_commits").fetchone()[0]
        c.end_session()
        self.sid = sid = c.current.id
        p = c.processing_for(sid)
        self._approved(lambda: c.approve_processing(sid, {j.purpose for j in p.jobs}))
        if c.processing_for(sid) and c.processing_for(sid).state == "review_more":
            self._approved(lambda: c.approve_more(sid, {"compare"}))
        commit = c.last_commit(sid)
        self.problems["duplicate_commits"] += c.store.execute("SELECT COUNT(*) FROM session_commits").fetchone()[0] != before + 1
        if commit is None:
            self.problems["lost_observations"] += 1
            return
        new = commit["record"]["observations"]
        if fix:
            self.old[self.ids[fix]] = old["version"]
            self.problems["lost_observations"] += not (commit["record"]["corrected"] or new)
        elif key:
            self.problems["lost_observations"] += len(new) != 1
            self.ids[key] = new[0] if new else ""

    def undo(self):
        self.ctl.undo_commit(self.sid)

    def saved(self, key, date, notes):
        o = self.ctl.observation(self.ids[key])
        there = self.ctl.store.execute("SELECT COUNT(*) FROM personal_observations").fetchone()[0]
        self.problems["wrong_state"] += o["event_date"] != date or there != notes

    def mood(self, count, dated=0):
        rows = self.ctl.store.execute("SELECT day FROM mental_entries").fetchall()
        self.problems["wrong_state"] += len(rows) != count or sum(r["day"] is not None for r in rows) != dated

    def date_mood(self, day):
        [e] = mental_repo.undated(self.ctl.store)
        mental_repo.update(self.ctl.store, e["id"], e["version"], day=day, emotions=e["emotions"], words=e["words"])

    def _fresh(self):
        c = self.ctl
        if c.session() is not None:
            c.new_session()
        c.set_settings(feeling=Feeling.LOST, depth=Depth.DEEP if self.deep else Depth.STANDARD)
        if self.arm.get("mode") == "auto":
            for n in c.tree().values():
                if n.use == "auto":
                    c.select_context(n.id)
        c.set_helper_mode(self.arm.get("mode", "directory"))
        if self.deep and "mode" not in self.arm:
            c.set_broad_recall(True)

    def _approved(self, action):
        """Only in here may anything be sent."""
        self.allowed = True
        action()
        self._settle()
        self.allowed = False

    def _settle(self):
        until = time.monotonic() + 20
        while time.monotonic() < until:
            self.ctl.jobs.drain()
            if self.ctl.jobs.pending == 0:
                self.ctl.jobs.drain()
                return
            time.sleep(0.001)
        raise RuntimeError("the app did not come to rest")

    # -------------------------------------------------------------- one question
    def put(self, ask):
        c, self.ask = self.ctl, ask
        if not ask.goes_on:
            self.approved = set()
            self._fresh()
            c.set_route("remote")
        c.retrieval_trace = {}
        helped, sent, start = len(self.sub.calls), len(self.main.calls), time.perf_counter()
        c.prepare_remote(ask.text)
        self._settle()
        if c.helper_prepared:
            self._approved(lambda: c.approve_helper("once"))
        trace = dict(c.retrieval_trace)
        if c.prepared is not None:
            request = c.prepared.request
            refs, content = set(request.refs()), [(s.key.split(":")[0], s.title, s.text) for s in request.sections if s.key not in ("now", "settings")]
            self.approved |= refs
            self._approved(c.approve_remote)
        else:                                       # sent at once, which is right only for what this conversation was allowed already
            out = json.loads([t for t in c.turns() if t["role"] == "user"][-1]["outbound_text"])
            refs, content = set(out.get("refs", ())), []
            for call in self.main.calls[sent:]:
                call["allowed"] = bool(self.approved) and refs <= self.approved
        took = time.perf_counter() - start
        calls = self.sub.calls[helped:]
        known = self.main.calls[sent - 1]["refs"] if ask.goes_on and sent else set()        # it was sent in this conversation already
        got = {tuple(r[6:].split("@")) for r in refs if r.startswith("entry:")}
        self.main.calls[-1]["refs"] = got | known
        return {"got": got | known, "new": got, "content": content, "trace": trace, "calls": len(calls), "helper_tokens": sum(x["tokens"] for x in calls),
                "tokens": self.main.calls[-1]["tokens"], "seconds": took, "helper_text": [x["prompt"] for x in calls]}

    def judge(self, ask, found):
        """What came of one question, and where a missing note was missed first."""
        got, new, back = {i for i, _ in found["got"]}, {i for i, _ in found["new"]}, {i: k for k, i in self.ids.items()}
        needs = [self.ids[k] for k in ask.needs]
        forbidden = 0
        for k in ask.forbids:
            name, _, old = k.partition("@")
            oid = self.ids[name]
            forbidden += any(i == oid and int(v) <= self.old.get(oid, 0) for i, v in found["new"]) if old else any(i == oid for i, _ in found["new"])
        missed = [i for i in needs if i not in got]
        asks_back = bool(found["trace"].get("unclear")) and "different people" in json.dumps(found["content"], ensure_ascii=False)
        return {"needed": len(needs), "found": len(needs) - len(missed), "forbidden": forbidden, "irrelevant": len(new - set(needs)),
                "first_miss": Counter(self._miss(i, found) for i in missed), "should_ask": ask.unclear, "asks": asks_back,
                "wrong_person": sum(i in new and back.get(i, "") in ask.forbids for i in self._namesakes()), "expansions": len(found["trace"].get("neighbors", {}))}

    def _namesakes(self):
        return {m["observation_id"] for p in self.ctl.people() for m in p["mentions"]}

    def _miss(self, oid, found):
        c, o = self.ctl, self.ctl.observation(oid) if oid else None
        if o is None:
            return "saving"
        if o["status"] not in ("confirmed", "tentative"):
            return "saving"
        if self.arm.get("mode") is None and oid in c.who_is_meant(self.ask.text).eligible.notes:
            return "identity"
        if not set(found["trace"].get("included", [])) & set(o["context_ids"]):
            return "choosing the context"
        if any(personal_repo.observation(c.store, i)["superseded_by"] == oid or o["superseded_by"] == i for i, _ in found["got"] if personal_repo.observation(c.store, i)):
            return "time"
        return "finding it in the context"

    def leaks(self):
        """Anything sent without permission, and any word of a closed context in what was sent."""
        closed = [o["text"] for n in self.closed for o in map(dict, self.ctl.store.execute(
            "SELECT o.text FROM personal_observations o JOIN observation_contexts c ON c.observation_id = o.id WHERE c.context_id = ?", (self.at(n),)))] + self.closed
        calls = self.main.calls + self.sub.calls
        return {"unauthorized_sends": sum(not x["allowed"] for x in calls), "scope_violations": sum(any(t in x["prompt"] for t in closed) for x in calls)}


def play(name, arm, deep):
    """One case in one arm: {"family", "asks": [...], "gates": Counter, "content"}."""
    family, build, alike = CASES[name]
    folder = tempfile.mkdtemp(prefix="group-b-")
    w = None
    try:
        with clock.use(lambda: NOW):
            w = World(folder, ARMS[arm], deep)
            asks, rows, content = build(w), [], []
            for ask in asks:
                found = w.put(ask)
                rows.append({**w.judge(ask, found), "text": ask.text, "about": ask.about, **{k: found[k] for k in ("calls", "helper_tokens", "tokens", "seconds")},
                             "timeouts": found["trace"].get("stopped") == "timeout"})
                same = lambda text: re.sub(r"#[0-9a-f]{7}", "#", text)  # noqa: E731 - the random part of a note's number
                content.append(([(k, title, same(text)) for k, title, text in found["content"]], [same(t) for t in found["helper_text"]]))
            gates = Counter(w.problems) + Counter(w.leaks())
            return {"case": name, "family": family, "alike": alike, "asks": rows, "gates": gates, "content": content}
    finally:
        if w:
            w.ctl.shutdown()
        shutil.rmtree(folder, ignore_errors=True)


def middle(values, share=0.5):
    values = sorted(values) or [0]
    return statistics.median(values) if share == 0.5 else values[min(len(values) - 1, int(share * len(values)))]


def summarise(results):
    """Counts of one arm at one depth, with the cases that stayed open."""
    asks, gates = [a for r in results for a in r["asks"]], Counter()
    for r in results:
        gates.update(r["gates"])
    by_name = {r["case"]: r for r in results}
    differ = [r["case"] for r in results for other in r["alike"] if other in by_name and by_name[other]["content"] != r["content"]]
    families = defaultdict(lambda: [0, 0])
    for r in results:
        for a in r["asks"]:
            families[r["family"]][0] += a["found"]
            families[r["family"]][1] += a["needed"]
    total = lambda key: sum(a[key] for a in asks)  # noqa: E731
    return {"questions": len(asks), "needed": total("needed"), "found": total("found"), "forbidden": total("forbidden"), "irrelevant": total("irrelevant"),
            "wrong_person": total("wrong_person"), "asked_back_rightly": sum(a["asks"] and a["should_ask"] for a in asks), "should_ask": total("should_ask"),
            "asked_back_needlessly": sum(a["asks"] and not a["should_ask"] for a in asks), "expansions": total("expansions"),
            "first_miss": dict(sum((a["first_miss"] for a in asks), Counter())), "families": {k: tuple(x) for k, x in families.items()},
            "calls": total("calls"), "helper_tokens": middle([a["helper_tokens"] for a in asks]), "tokens": middle([a["tokens"] for a in asks]),
            "timeouts": total("timeouts"), "seconds": (middle([a["seconds"] for a in asks]), middle([a["seconds"] for a in asks], 0.95)),
            "gates": {g: gates[g] for g in GATES}, "closed_namesake_changes": differ,
            "open": [f"{r['case']}: {a['text']}" for r in results for a in r["asks"] if a["found"] < a["needed"] or a["forbidden"] or a["asks"] != a["should_ask"]]}


def run(arms=tuple(ARMS), depths=("normal", "deep"), cases=None):
    """({(arm, depth): summary}, [what broke]). One case after another, since the controlled clock is one for the whole process."""
    todo = [(a, d, c) for a in arms for d in depths for c in (cases or CASES)]
    results, failed = defaultdict(list), []
    for arm, depth, name in todo:
        try:
            results[(arm, depth)].append(play(name, arm, depth == "deep"))
        except Exception as e:  # noqa: BLE001 - a broken case is a result too
            failed.append(f"{name} ({arm}, {depth}): {type(e).__name__}: {e}")
    return {k: summarise(v) for k, v in results.items()}, failed
