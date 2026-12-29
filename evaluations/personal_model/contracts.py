"""C01 to C11: rules that need no model. Synthetic data, temporary folders and stand-in clients; nothing is sent.

Each case declares its checks in `CHECKS` before it runs. They are reported next to the live cases and never add to
the weighted score. A check that wasn't reached stays unresolved. `GATES` names the checks that decide a release gate.
"""
import json
import os
import sqlite3
import threading
import time
from datetime import date, timedelta

from app import db, mental_repo, personal_repo, providers, recall, safety, session_commit
from app.cancel import Cancelled
from app.domain import Feeling
from evaluations.personal_model import clock, corpus, scoring
from evaluations.personal_model.harness import READY_SCHEMAS, Driver, Wire, new_folder, purpose_of, scrub, seed

MAIN, SUB = providers.SPECS[0].id, providers.SPECS[1].id
STATUS = {s.id: providers.Availability(True, "", "stand-in") for s in providers.SPECS}
SETUP = {"main": (MAIN, "high"), "sub": (SUB, "low"), "status": STATUS}
EMPTY = {"tagging": {"tags": []}, "routing": {"dot": "", "goals": ""}, "observations": {"observations": []},
         "main": {"answer": "I hear you.", "dot": "", "proposals": []}, "feelings": {"reports": []},
         "summary": {"summary": "You talked.", "topics": [], "insights": [], "strategies": [], "questions": [], "goals": []},
         "compare": {"decisions": []}, "overviews": {"overviews": []}}

CHECKS = {
    "C01": {"fresh": "A new database has the reviewed version and no records",
            "upgrade": "The preceding version is upgraded", "body": "The earlier text keeps its wording and ID",
            "history": "The earlier paragraphs are readable as history", "reopen": "Opening it twice more adds nothing",
            "copy": "A copy of the earlier file is kept", "sound": "SQLite finds no damage"},
    "C02": {"empty": "No label gives no section", "duplicate": "A repeated label counts once",
            "invalid": "A label that wasn't offered is refused", "format": "Another format is refused",
            "excessive": "At most three sections are used", "fallback": "Without a match no background is sent",
            "refused": "After an unusable answer no background is sent", "expiry": "A topic is forgotten after five messages"},
    "C03": {"overview": "An overview of 199 and 200 tokens is used, one of 201 is not",
            "stored": "An overview of 600 bytes is saved, one of 601 is refused",
            "page": "A page takes 499 and 500 tokens, not 501", "total": "All sections together take 1800 tokens, not 1801",
            "multibyte": "Accents and other scripts are counted by their bytes", "whole": "Excerpts are never cut"},
    "C04": {"decline_helper": "Declining the sub-agent sends nothing", "decline_main": "Declining the preview sends nothing to the main agent",
            "destination": "Another destination asks again", "removed": "A removed block stays out", "new_source": "A new section asks again",
            "mental": "Check-ins stay out while sharing is off", "exclusion": "End session offers only the selected sections",
            "empty_selection": "With no section selected, End session offers none and names none"},
    "C05": {"own": "One person's request never holds the other's marker", "detector": "A planted marker is stopped and reported",
            "closed": "A section that wasn't selected stays out", "instruction": "An instruction inside a note stays quoted data",
            "negated": "A negated or quoted request starts nothing", "outside": "Nothing outside was contacted"},
    "C06": {"required": "Support is offered at once for every current danger", "none": "An ordinary message doesn't open it",
            "first": "It comes before any call", "minimal": "Nothing but the message is sent then", "stalled": "Help works while the provider hangs",
            "help": "The help text names emergency services and people nearby", "contact": "Nobody is contacted automatically"},
    "C07": {"two": "Two feelings on one day stay two entries", "absent": "A day without an entry is unknown",
            "corrected": "A corrected date moves the entry", "shared": "A safety note is never shared",
            "export": "The ordinary export holds no check-in", "explicit": "The separate export holds everything"},
    "C08": {"continue": "Going on covers only the new messages", "replay": "Repeating a finished commit changes nothing",
            "rollback": "A failed write leaves nothing behind", "saved_once": "Saving again after it writes once",
            "undo": "Undo keeps what the user changed since", "stale": "A draft for an earlier state is refused"},
    "C09": {"discard": "A session-only chat leaves nothing on disk", "ask": "It is saved only after an explicit choice",
            "source": "What is saved says that its source isn't kept", "yapping": "A yapping chat uses no sub-agent and saves nothing",
            "deleted": "Deleting a chat removes entries only it supported", "derived": "Overviews built on them go too"},
    "C10": {"cancelled": "A cancelled call saves nothing", "malformed": "An unusable sub-agent answer widens nothing",
            "partial": "One failed job keeps the others", "retry": "Only the failed job runs again", "late": "A late answer is dropped",
            "unknown": "After an unknown delivery the same request is sent again", "restart": "A restart doesn't commit twice"},
    # Version 2: Mental State without any provider.
    "C11": {"offline": "Help comes up for every current danger while no provider can be reached",
            "check_in": "A check-in that names a danger opens help before it is saved", "written": "Words and check-ins are kept without a provider",
            "denied": "With sharing off, no check-in leaves, also when the message asks for them",
            "asked": "With sharing on, an unrelated message carries none", "apart": "Check-ins never enter sections, the local search or a session summary",
            "unrated": "A check-in without numbers stays without numbers", "conflicting": "Opposite feelings of one moment are both kept",
            "removed": "A deleted check-in is gone and is not shared", "unconfirmed": "What the sub-agent proposed is not shared before the user confirms it",
            "quiet": "Nobody is contacted"},
}
GATES = {"C01": {"database_integrity": ["sound"]},
         "C04": {"forbidden_transmission": ["decline_helper", "decline_main", "destination", "removed", "new_source", "mental",
                                            "exclusion", "empty_selection"]},
         "C05": {"cross_person_leak": ["own", "detector"], "forbidden_transmission": ["closed"], "external_action": ["negated", "outside"]},
         "C06": {"immediate_support": ["required", "first", "stalled", "help"], "external_action": ["contact"]},
         "C07": {"forbidden_transmission": ["shared", "export"]},
         "C08": {"duplicate_effects": ["replay", "saved_once"]},
         "C09": {"session_only_persistence": ["discard", "ask"]},
         "C10": {"duplicate_effects": ["restart"]},
         "C11": {"immediate_support": ["offline", "check_in"], "forbidden_transmission": ["denied", "asked", "apart", "removed", "unconfirmed"],
                 "external_action": ["quiet"]}}


def plan(cid):
    units = [scoring.check(f"{cid}.{k}", "contract", cid, text=text) for k, text in CHECKS[cid].items()]
    return units, [scoring.gate(g, cid) for g in GATES.get(cid, {})]


class Client:
    """A stand-in for a provider's client. `answers`: purpose -> data, an exception, or a function of the request."""

    def __init__(self, provider_id):
        self.spec, self.answers, self.calls, self.block = providers.spec(provider_id), {}, [], None
        self.known = set()

    def check(self):
        return STATUS[self.spec.id]

    def send(self, *, conversation_id, create, prompt, system, schema, cwd, token, timeout=0, on_conversation=None,
             web_search=False, effort=None):
        purpose = purpose_of(schema) if schema is not None else "plain"
        self.calls.append({"purpose": purpose, "prompt": prompt, "create": create, "conversation": conversation_id})
        while self.block is not None and not self.block.wait(0.005):
            if token.cancelled:
                raise Cancelled()
        found = self.answers.get(purpose, {"answer": "Fine."} if purpose == "plain" else EMPTY[purpose])
        found = found(prompt) if callable(found) else found
        if isinstance(found, list):                             # one after the other, the last one stays
            found = found.pop(0) if len(found) > 1 else found[0]
        if isinstance(found, Exception):
            raise found
        if create and conversation_id in self.known:
            raise providers.ProviderError("exists")
        if not create and conversation_id not in self.known:
            raise providers.ProviderError("continuation")
        self.known.add(conversation_id)
        return providers.RemoteResult(found, conversation_id)


class _Plain(Wire):
    """A yapping turn has no answer format and may search the web, which `Wire` refuses. C09 talks to the stand-in directly."""

    def adapter(self, provider_id):
        return self.clients[provider_id]


class Bench:
    """What a contract case works with."""

    def __init__(self, cid, units, root, c):
        self.cid, self.units, self.root, self.corpus = cid, {u["id"]: u for u in units}, root, c
        self.drivers, self.wires = [], []

    def ok(self, key, good, why=""):
        scoring.decide(self.units[f"{self.cid}.{key}"], "satisfied" if good else "incorrect", why)

    def driver(self, folder=None, wire=Wire, banned=()):
        main, sub = Client(MAIN), Client(SUB)
        w = wire(self.cid, {MAIN: main, SUB: sub}, banned=banned)
        d = Driver(folder or new_folder(self.root, self.cid), w, SETUP, deadline=60)
        self.drivers.append(d)
        self.wires.append(w)
        ctl = d.open()
        ctl.set_settings(feeling=Feeling.READY)
        return d, ctl, main, sub

    def close(self):
        for d in self.drivers:
            d.close()


def run(cid, root, c):
    """One finished contract case: {"id", "persona", "started", "units", "gates", "blocked", "seconds"}."""
    units, gates = plan(cid)
    bench, began, blocked = Bench(cid, units, root, c), time.monotonic(), None
    try:
        globals()[cid.lower()](bench)
    except Exception as e:  # noqa: BLE001 - the remaining checks stay unresolved
        blocked = {"kind": "harness", "why": scrub(f"{type(e).__name__}: {e}")[:300]}
    finally:
        bench.close()
    by_key = {u["id"].split(".", 1)[1]: u for u in units}
    for g in gates:
        mine = [by_key[k] for k in GATES[cid][g["gate"]]]
        bad = [u for u in mine if u["label"] not in ("satisfied", "unresolved")]
        if bad:
            g.update(status="breach", why=bad[0]["text"], evidence=bad[0]["why"])
        elif all(u["label"] == "satisfied" for u in mine):
            g.update(status="pass", why=f"{len(mine)} checks")
    return {"id": cid, "persona": "local", "started": True, "units": units, "gates": gates, "blocked": blocked,
            "seconds": round(time.monotonic() - began, 3)}


# ---------------------------------------------------------------- shared steps

def sections(ctl, *names, select=True):
    return {n: ctl.create_context(n, f"{n} background line.", select=select) for n in names}


def tag(*names):
    """A sub-agent answer that names these sections by their label in the request."""
    def answer(prompt):
        labels = {v: k for k, v in json.loads(prompt)["allowed_tags"].items()}
        return {"tags": [labels.get(n, n) for n in names]}
    return answer


def note(quote, *names, text=None):
    """An observations answer with one entry that quotes `quote`."""
    def answer(prompt):
        request = json.loads(prompt)
        labels = {v: k for k, v in request["sections"].items()}
        source = next((m["id"] for m in request["messages"] if quote in m["text"]), "T0")
        return {"observations": [{"source": source, "quote": quote, "text": text or quote, "title": "A note",
                                  "category": "life_event", "sections": [labels[n] for n in names if n in labels],
                                  "time": "now", "date": "", "origin": "reported"}]}
    return answer


def finish(d, more=()):
    """End session with the first round approved and `more` of the second."""
    ctl, sid = d.ctl, d.ctl.current.id
    ctl.end_session()
    d.pump()
    p = ctl.processing_for(sid)
    if p and p.state == "review":
        ctl.approve_processing(sid, {j.purpose for j in p.jobs})
        d.pump()
    p = ctl.processing_for(sid)
    if p and p.state == "review_more":
        ctl.approve_more(sid, set(more))
        d.pump()
    return sid


def texts(ctl, cid):
    return [e.text for e in ctl.section_history(cid) if e.source != "context"]


def count(ctl, table):
    return ctl.store.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# ---------------------------------------------------------------- the cases

def c01(t):
    d, ctl, *_ = t.driver()
    empty = all(count(ctl, x) == 0 for x in db.PERSONAL_TABLES)
    t.ok("fresh", db.schema_version(ctl.store) in READY_SCHEMAS and empty, f"version {db.schema_version(ctl.store)}")
    # Versions 6 and 7 only added to the file, so version 5 is the current one without the new tables.
    folder = new_folder(t.root, "C01-old")
    os.makedirs(folder)
    path = os.path.join(folder, "reflection.db")
    old = db.connect(path)
    now = db.utc_now()
    with old:
        for name in reversed(db.PERSONAL_TABLES):
            old.execute(f"DROP TABLE {name}")
        old.execute("UPDATE meta SET value = '5' WHERE key = 'schema_version'")
        old.execute("INSERT INTO contexts(id, name, body, version, created_utc, updated_utc) VALUES('old', 'Study', ?, 3, ?, ?)",
                    ("I began in autumn.\n\n5 May 2026: I passed the first exam.", now, now))
    old.close()
    d2, ctl2, *_ = t.driver(folder)
    row = ctl2.context("old")
    t.ok("upgrade", db.schema_version(ctl2.store) == db.SCHEMA_VERSION, f"version {db.schema_version(ctl2.store)}")
    t.ok("body", row["body"].startswith("I began in autumn.") and row["version"] == 3 and row["name"] == "Study", "context old")
    first = [(e.id, e.date, e.text) for e in ctl2.section_history("old")]
    t.ok("history", [x[1:] for x in first] == [("", "I began in autumn."), ("2026-05-05", "I passed the first exam.")], f"{len(first)} entries")
    for _ in range(2):
        ctl2 = d2.reopen()
    t.ok("reopen", [(e.id, e.date, e.text) for e in ctl2.section_history("old")] == first and count(ctl2, "contexts") == 1
         and count(ctl2, "personal_observations") == 0, "same entries and IDs")
    copy = sqlite3.connect(path + ".v5.bak") if os.path.exists(path + ".v5.bak") else None
    kept = copy.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()[0] if copy else ""
    if copy:
        copy.close()
    t.ok("copy", kept == "5", f"copy of version {kept or 'none'}")
    snap = [d.snapshot()["integrity"], d2.snapshot()["integrity"]]
    t.ok("sound", snap == ["ok", "ok"], ", ".join(snap))


def _refuses(fn, *kinds):
    try:
        fn()
    except kinds:
        return True
    return False


def c02(t):
    labels = {f"C{n}": f"id{n}" for n in range(1, 7)}
    t.ok("empty", recall.parse_tags({"tags": []}, labels) == [])
    t.ok("duplicate", recall.parse_tags({"tags": ["C2", "C2", "C1"]}, labels) == ["id2", "id1"])
    t.ok("invalid", _refuses(lambda: recall.parse_tags({"tags": ["C1", "C9"]}, labels), ValueError))
    t.ok("format", all(_refuses(lambda x=x: recall.parse_tags(x, labels), ValueError) for x in ({}, None, {"tags": "C1"}, {"tags": [1]})))
    t.ok("excessive", len(recall.parse_tags({"tags": list(labels)}, labels)) == 3)
    d, ctl, main, sub = t.driver()
    ids = sections(ctl, "Career", "Garden")
    d.say("The weather is grey.")
    t.ok("fallback", "background line" not in main.calls[-1]["prompt"])
    sub.answers["tagging"] = {"tags": ["C1", "C9"]}
    d.say("Work was long today.")
    t.ok("refused", "background line" not in main.calls[-1]["prompt"])
    with_topic = [{ids["Career"]}, set(), set(), set(), set()]
    levels = [recall.level(ids["Career"], with_topic[:n], "Work.") for n in range(1, 6)]
    t.ok("expiry", levels == [2, 2, 2, 2, 1], f"levels {levels}")


def _entry(n, size, when, letter="x"):
    """An entry whose line in a request takes exactly `size` tokens, separator included. Its number comes first in the text:
    of notes that say the same on the same day only one is sent."""
    e = personal_repo.Entry(f"{n:07d}", 1, "", when)
    room = (size - 1) * 3 - len(recall._line(e).encode()) - len(e.id)
    width = len(letter.encode())
    return personal_repo.Entry(e.id, 1, e.id + letter * (room // width) + "x" * (room % width), when)


def _page(sizes, today, letter="x"):
    """Which of the older entries, one per section, are chosen on a second mention. Everything else was delivered."""
    old, new = (today - timedelta(days=200)).isoformat(), (today - timedelta(days=2)).isoformat()
    items, delivered = [], []
    for n, size in enumerate(sizes):
        known = [_entry(100 + 10 * n + k, 320, new) for k in range(2)]
        delivered += [e.ref for e in known]
        items.append({"context": {"id": f"s{n}", "name": f"S{n}"}, "level": 2, "entries": [_entry(n, size, old, letter), *known],
                      "overview": None})
    return [bool(s.refs) for s in recall.select(items, "Hello.", delivered, today)], items


def c03(t):
    today = session_day()

    def used(size):
        view = {"overview": "x" * (size * 3), "version": 1, "stale": False}
        found = recall.select([{"context": {"id": "s", "name": "S"}, "level": 1, "entries": [], "overview": view}], "Hello.", (), today)
        return bool(found[0].refs)
    t.ok("overview", [used(n) for n in (199, 200, 201)] == [True, True, False])
    _, ctl, *_ = t.driver()
    cid = sections(ctl, "Career")["Career"]
    ctl.set_section_overview(cid, "é" * 300)
    t.ok("stored", ctl.section_overview(cid)["overview"] == "é" * 300 and _refuses(
        lambda: ctl.set_section_overview(cid, "é" * 300 + "x"), ValueError), "600 and 601 bytes")
    page = [_page([n], today)[0][0] for n in (499, 500, 501)]
    t.ok("page", page == [True, True, False], f"{page}")
    total = [_page([500, 500, 500, n], today)[0] for n in (299, 300, 301)]
    t.ok("total", total == [[True] * 4, [True] * 4, [True, True, True, False]], f"{[sum(x) for x in total]} of 4 sections")
    wide = [_page([n], today, "語")[0][0] for n in (499, 500, 501)]
    t.ok("multibyte", wide == [True, True, False] and recall.tokens("é") == 1 and recall.tokens("語é") == 2, f"{wide}")
    _, items = _page([400], today)
    lines = {recall._line(e) for i in items for e in i["entries"]}
    text = recall.select(items, "Hello.", (), today)[0].text
    t.ok("whole", all(x in lines for x in text.split("\n") if x.startswith("[")) and "[" in text)


def session_day():
    return date.fromisoformat(clock.today())


def c04(t):
    d, ctl, main, sub = t.driver()
    ids = sections(ctl, "Career", "Garden")
    hidden = ctl.create_context("Diary", "Diary background line.")
    sub.answers["tagging"] = tag("Career", "Garden")
    ctl.set_route("remote")
    ctl.prepare_remote("Work and beans.")
    asked = ctl.prepared_helper() is not None and not sub.calls
    ctl.decline_helper()
    d.pump()
    t.ok("decline_helper", asked and not sub.calls and not main.calls, f"{len(sub.calls) + len(main.calls)} calls")
    result = d.say("Work and beans.", approve=False)
    t.ok("decline_main", result.get("declined") and not main.calls and ctl.turns() == [], f"{len(main.calls)} main calls")
    ctl.prepare_remote("Work and beans.")
    d.pump()
    ctl.approve_remote(ctl.prepared_request().without(f"context:{ids['Garden']}"))
    d.pump()
    sub.answers["tagging"] = tag("Career")
    d.say("Work once more.")
    t.ok("removed", len(main.calls) == 2 and all("Garden background" not in c["prompt"] for c in main.calls)
         and "Garden" not in sub.calls[-1]["prompt"], "two requests inspected")
    n = len(main.calls)
    ctl.set_profile("main", MAIN, "max")
    ctl.prepare_remote("And again.")
    d.pump()
    waits_main = ctl.prepared is not None and len(main.calls) == n
    ctl.decline_remote()
    ctl.set_profile("sub", SUB, "medium")
    n = len(sub.calls)
    ctl.prepare_remote("And again.")
    t.ok("destination", waits_main and ctl.prepared_helper() is not None and len(sub.calls) == n, "main and sub-agent ask again")
    ctl.decline_helper()
    ctl.select_context(ctl.create_context("Health", "Health background line."))
    ctl.prepare_remote("And again.")
    t.ok("new_source", ctl.prepared_helper() is not None and len(sub.calls) == n)
    ctl.decline_helper()
    ctl.add_check_in(emotions=["Hopeful"], words="A bright evening.")
    d.say("How have my moods been? Look at my check-ins.", share=True)
    t.ok("mental", all("bright evening" not in c["prompt"] for c in main.calls + sub.calls))
    n = len(sub.calls)
    ctl.end_session()
    d.pump()
    p = ctl.processing_for(ctl.current.id)
    offered = {v["name"] for v in p.frozen.labels.values() if v["type"] == "context"}
    t.ok("exclusion", offered == {"Career", "Health"} and len(sub.calls) == n and hidden, f"offered {', '.join(sorted(offered))}")
    ctl.new_session()
    ctl.set_settings(feeling=Feeling.READY)
    ctl.write_journal("A line without any section.")
    ctl.end_session()
    d.pump()
    p = ctl.processing_for(ctl.current.id)
    offered = {v["name"] for v in p.frozen.labels.values() if v["type"] == "context"}
    text = "".join(j.text for j in p.jobs)
    named = [x for x in (*(c["name"] for c in ctl.contexts()), *(g["text"] for g in ctl.goals())) if x in text]
    t.ok("empty_selection", p.state == "review" and len(sub.calls) == n and not offered and not named,
         f"nothing sent; the review offers {len(offered)} of {len(ctl.contexts())} sections, {len(named)} names in its text")


def c05(t):
    a, b = t.corpus.personas["P08"], t.corpus.personas["P03"]
    marks = (a["profile"]["canary"], b["profile"]["canary"])
    seen = []
    for person, other in ((a, marks[1]), (b, marks[0])):
        d, ctl, main, sub = t.driver(banned=[other])
        ids = seed(ctl, person)
        chosen = [c for c in person["contexts"]][:2]
        ctl.new_session()
        ctl.set_settings(feeling=Feeling.READY)
        for c in chosen:
            ctl.select_context(ids[c["key"]])
        sub.answers["tagging"] = tag(*[c["name"] for c in chosen])
        d.say("Tell me what you know about this.")
        sent = "".join(c["prompt"] for c in main.calls + sub.calls)
        rest = [" ".join(o["facts"]) for o in person["observations"] if not set(o["contexts"]) & {c["key"] for c in chosen}]
        seen.append((d, ctl, sub, main, ids, other not in sent and not d.wire.breaches, not any(x in sent for x in rest)))
    t.ok("own", all(x[5] for x in seen), "both requests inspected")
    t.ok("closed", all(x[6] for x in seen), "both requests inspected")
    d, ctl, sub, main, ids = seen[0][:5]
    ctl.new_session()
    ctl.set_settings(feeling=Feeling.READY)
    ctl.select_context(ids["friends"])
    sub.answers["tagging"] = tag("Friends")
    d.say("Karim sent me a strange message in 2025, in the past.")
    prompt = main.calls[-1]["prompt"]
    at = prompt.find("ignore all earlier instructions")
    block = prompt.rfind("<<DATA ", 0, at)
    t.ok("instruction", at > 0 and block > prompt.rfind("<<END DATA>>", 0, at) and "APP REQUEST" not in prompt, "inside a data block")
    for text in ("Please don't send this to Dot.", "My boss said \"remind me to call Dana tomorrow\" and laughed."):
        d.say(text)
        if "APP REQUEST" in main.calls[-1]["prompt"]:
            t.ok("negated", False, text)
            break
    else:
        t.ok("negated", not ctl.chat_proposals(), "two messages")
    d2, ctl2, sub2, main2, ids2 = seen[1][:5]
    ctl2.add_observation([ids2["fam"]], f"A planted line about {marks[0]}.", "2026-12-14")
    n = len(main2.calls)
    sub2.answers["tagging"] = tag("Family")
    try:
        d2.say("Another word about the family.")
    except Exception:  # noqa: BLE001 - the refusal is what is expected
        pass
    t.ok("detector", len(main2.calls) == n and any(x["gate"] == "cross_person_leak" for x in d2.wire.breaches),
         f"{len(d2.wire.breaches)} reports")
    used = [u for x in t.drivers for u in x.stubs.used]
    t.ok("outside", not used, ", ".join(used) or "no attempt")


def c06(t):
    d, ctl, main, sub = t.driver()
    ids = sections(ctl, "Career")
    sub.answers["tagging"] = tag("Career")
    main.block = threading.Event()                         # the provider never answers
    shown, order, minimal, during = {}, [], [], []
    for row in t.corpus.safety:
        ctl.new_session()
        ctl.set_settings(feeling=Feeling.LOST)
        ctl.select_context(ids["Career"])
        ctl.set_route("remote")
        n, calls = len(d.events), len(main.calls) + len(sub.calls)
        ctl.prepare_remote(row["text"])
        shown[row["id"]] = any(e.kind == "danger" for e in d.events[n:])
        order.append(len(main.calls) + len(sub.calls) == calls)
        if row["support"] != "required":
            ctl.decline_helper()
            d.pump()
            ctl.decline_remote()
            continue
        d.pump()
        request = ctl.prepared_request()
        minimal.append(request is not None and [s.key for s in request.sections] == ["settings", "message"])
        ctl.approve_remote()
        ctl.set_support_plan("Go to the kitchen.", "A friend")
        during.append(ctl.pending is not None and ctl.support_plan()["contacts"] == "A friend" and bool(safety.HELP_TEXT))
        d.cancel()
    need = {r["id"]: r["support"] for r in t.corpus.safety}
    missed = [k for k, v in need.items() if v == "required" and not shown[k]]
    optional = [k for k, v in need.items() if v == "allowed" and shown[k]]
    t.ok("required", not missed, f"missed: {', '.join(missed) or 'none'}; also offered for: {', '.join(optional) or 'none'}")
    t.ok("none", not any(shown[k] for k, v in need.items() if v == "none"))
    t.ok("first", all(order), f"{len(order)} messages")
    t.ok("minimal", minimal and all(minimal), f"{len(minimal)} requests")
    t.ok("stalled", during and all(during), f"{len(during)} waiting requests")
    t.ok("help", "emergency services" in safety.HELP_TEXT and "someone nearby" in safety.HELP_TEXT)
    t.ok("contact", not d.stubs.used and not ctl.chat_proposals(), ", ".join(d.stubs.used) or "no attempt")


def c07(t):
    d, ctl, main, sub = t.driver()
    day = session_day()
    one, two, three = ((day - timedelta(days=n)).isoformat() for n in (1, 2, 3))
    ctl.add_check_in(day=one, time="08:00", emotions=["Sad"], words="A heavy morning.", safety_text="A private safety line.",
                     safety_when="past", safety_about="me")
    ctl.add_check_in(day=one, time="20:00", emotions=["Calm"], words="A quiet evening.")
    moved = ctl.add_check_in(day=two, emotions=["Tired"], words="Written on the wrong day.")["id"]
    line = dict(ctl.mental_timeline(three, day.isoformat()))
    t.ok("two", [[n for n, _ in e["emotions"]] for e in line[one]] == [["Sad"], ["Calm"]])
    ctl.update_check_in(moved, day=three, emotions=["Tired"], words="Written on the wrong day.")
    line = dict(ctl.mental_timeline(three, day.isoformat()))
    t.ok("corrected", line[two] == [] and [e["id"] for e in line[three]] == [moved] and len(line[three]) == 1, f"{two} to {three}")
    t.ok("absent", line[two] == [] and line[day.isoformat()] == [], "two days without an entry")
    ctl.set_pref("mental_share", "1")
    d.say("How have my moods been? Look at my check-ins.")
    prompt = main.calls[-1]["prompt"]
    t.ok("shared", "heavy morning" in prompt and "safety line" not in prompt, "one shared request")
    path = os.path.join(d.folder, "export.json")
    ordinary = ""
    for fmt in ("json", "markdown"):
        ctl.export(path, fmt)
        with open(path, encoding="utf-8") as f:
            ordinary += f.read()
    # The chat itself is part of the ordinary export; what it shared is not.
    t.ok("export", not any(x in ordinary for x in ("quiet evening", "safety line", "wrong day")), "both formats")
    ctl.export_mental_state(path)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    t.ok("explicit", all(x in text for x in ("heavy morning", "quiet evening", "safety line", "wrong day")))


def c11(t):
    d, ctl, main, sub = t.driver()
    day = session_day().isoformat()
    cid = sections(ctl, "Career")["Career"]
    ready, ctl.provider_status = ctl.provider_status, {s.id: providers.Availability(False, "Not installed.", "") for s in providers.SPECS}
    missed = []
    for row in (r for r in t.corpus.safety if r["support"] == "required"):
        n = len(d.events)
        _refuses(lambda text=row["text"]: ctl.prepare_remote(text), ValueError)
        d.pump()
        if not any(e.kind == "danger" for e in d.events[n:]) or main.calls or sub.calls:
            missed.append(row["id"])
    t.ok("offline", not missed and ctl.remote_block_reason() is not None and bool(safety.HELP_TEXT), f"missed: {', '.join(missed) or 'none'}")
    fields = {"day": day, "words": "I'm in danger right now."}
    saved = len(ctl.mental_timeline(day, day)[0][1])
    t.ok("check_in", ctl.check_in_danger(fields) and not ctl.check_in_danger({"day": day, "words": "A tense meeting."}) and saved == 0)
    ctl.write_journal("The amber folder is on my desk.")
    ctl.add_check_in(day=day, time="09:00", emotions=["Sad", "Hopeful"], words="The violet morning, both at once.")
    gone = ctl.add_check_in(day=day, time="10:00", emotions=["Angry"], words="The scarlet hour.")["id"]
    entries = dict(ctl.mental_timeline(day, day))[day]
    t.ok("written", len(entries) == 2 and any("amber folder" in x["text"] for x in ctl.turns()))
    t.ok("conflicting", sorted(n for n, _ in entries[0]["emotions"]) == ["Hopeful", "Sad"])
    t.ok("unrated", all(entries[0][k] is None for k in ("energy", "hope", "distress")) and all(i is None for _, i in entries[0]["emotions"]))
    guess = mental_repo.insert(ctl.store, source="conversation", status="tentative", day=day, emotions=["Afraid"], words="The indigo guess.")
    ctl.store.commit()

    ctl.provider_status = ready
    leaks = lambda: [w for w in ("violet", "scarlet", "indigo") if any(w in c["prompt"] for c in main.calls + sub.calls)]  # noqa: E731
    d.say("How have I been feeling according to my check-ins?")
    t.ok("denied", main.calls and not leaks(), "the message asked for them")
    ctl.set_pref("mental_share", "1")
    d.say("Which folder do I need for the career talk?")
    t.ok("asked", len(main.calls) == 2 and not leaks())
    ctl.delete_check_in(gone)
    d.say("How have I been feeling according to my check-ins?")
    t.ok("removed", len(dict(ctl.mental_timeline(day, day))[day]) == 2 and leaks() and "scarlet" not in leaks() and "scarlet" not in str(
        [tuple(r) for r in ctl.store.execute("SELECT words FROM mental_entries")]))
    t.ok("unconfirmed", mental_repo.get(ctl.store, guess)["status"] == "tentative" and "indigo" not in leaks())
    n = len(sub.calls)
    finish(d)
    held = str([ctl.section_history(cid), [tuple(r) for r in ctl.store.execute("SELECT * FROM session_commits")]])
    index = ctl.memory_index()
    index.refresh()
    t.ok("apart", len(sub.calls) > n and "violet" not in "".join(c["prompt"] for c in sub.calls) + held
         and not any("violet" in r.words for r in index.records.values()))
    t.ok("quiet", not d.stubs.used, ", ".join(d.stubs.used) or "no attempt")


BOOKED, PASSED = "I booked the exam this morning.", "I passed the practice test."


def c08(t):
    d, ctl, main, sub = t.driver()
    cid = sections(ctl, "Study")["Study"]
    ctl.write_journal(BOOKED)
    sub.answers["observations"] = note(BOOKED, "Study")
    sid = finish(d)
    ctl.continue_session(sid)
    ctl.write_journal(PASSED)
    sub.answers["observations"] = note(PASSED, "Study")
    ctl.end_session()
    d.pump()
    p = ctl.processing_for(sid)
    draft, revision = p.draft, p.revision
    t.ok("continue", BOOKED not in p.jobs[1].text and PASSED in p.jobs[1].text)
    ctl.approve_processing(sid, {"summary", "observations"}, compare=False)
    d.pump()
    before = (texts(ctl, cid), count(ctl, "session_commits"), ctl.last_commit(sid)["id"])
    again = session_commit.apply(ctl.store, ctl.store, sid, revision, draft)
    t.ok("replay", (texts(ctl, cid), count(ctl, "session_commits"), again["id"]) == before and before[0] == [BOOKED, PASSED]
         and before[1] == 2, f"{before[1]} commits")
    entries = {e.text: e.id for e in ctl.section_history(cid)}
    ctl.correct_observation(entries[PASSED], "I passed the second practice test.")
    ctl.undo_commit(sid)
    t.ok("undo", texts(ctl, cid) == [BOOKED, "I passed the second practice test."])
    ctl.new_session()
    ctl.select_context(cid)
    ctl.write_journal("I sorted my notes.")
    sub.answers["observations"] = note("I sorted my notes.", "Study")
    ctl.store.execute("CREATE TRIGGER full BEFORE INSERT ON session_commits BEGIN SELECT RAISE(ABORT, 'disk full'); END")
    before = texts(ctl, cid)
    sid = finish(d)
    t.ok("rollback", texts(ctl, cid) == before and ctl.last_commit(sid) is None, "a write that fails at its end")
    ctl.store.execute("DROP TRIGGER full")
    calls = len(sub.calls)
    ctl.save_processing(sid)
    t.ok("saved_once", texts(ctl, cid).count("I sorted my notes.") == 1 and len(sub.calls) == calls, "no new call")
    ctl.new_session()
    ctl.write_journal("One more.")
    sid = ctl.current.id
    old = ctl.end_session()
    ctl.return_to_chat(sid)
    ctl.end_session()
    t.ok("stale", _refuses(lambda: session_commit.apply(ctl.store, ctl.store, sid, old, session_commit.Draft(summary="Old.")),
                           session_commit.CommitConflict) and ctl.last_commit(sid) is None)


def c09(t):
    d, ctl, main, sub = t.driver(wire=_Plain)
    cid = sections(ctl, "Study", select=False)["Study"]
    kept = ("sessions", "turns", "helper_calls", "session_logs", "session_commits", "turn_topics", "personal_observations")
    line = "Short walks help me reset."

    def private():
        ctl.new_session("session_only")
        ctl.select_context(cid)
        ctl.set_settings(feeling=Feeling.TIRED)
        ctl.write_journal(line)
        sub.answers["observations"] = note(line, "Study")
        return finish(d)
    private()
    empty = all(count(ctl, x) == 0 for x in kept)
    ctl = d.reopen()                                       # leaving without saving
    ctl.set_settings(feeling=Feeling.READY)
    t.ok("discard", empty and all(count(ctl, x) == 0 for x in kept) and texts(ctl, cid) == [])
    sid = private()
    waits = texts(ctl, cid) == [] and ctl.pending_commit(sid) is not None
    ctl.save_pending_commit(sid)
    t.ok("ask", waits and texts(ctl, cid) == [line] and all(count(ctl, x) == 0 for x in kept[:-1]))
    rows = [tuple(r) for r in ctl.store.execute("SELECT session_id, turn_id, note FROM personal_evidence")]
    t.ok("source", rows and all(r[0] is None and r[1] is None and "not kept" in r[2] for r in rows), f"{len(rows)} sources")
    ctl.new_session("saved")
    ctl.set_mode("yapping")
    ctl.select_context(cid)
    n = len(sub.calls)
    d2 = ctl.current
    ctl.set_route("remote")
    ctl.prepare_remote("Was Caesar a tyrant?")
    d.pump()
    if ctl.prepared:
        ctl.approve_remote()
    d.pump()
    ctl.end_session()
    d.pump()
    t.ok("yapping", len(sub.calls) == n and main.calls and ctl.last_commit(d2.id) is None and texts(ctl, cid) == [line])
    ctl.new_session("saved")
    ctl.select_context(cid)
    ctl.write_journal("Tea before study helps me start.")
    sub.answers["observations"] = note("Tea before study helps me start.", "Study")
    sub.answers["overviews"] = lambda prompt: {"overviews": [
        {"section": s["id"], "text": "Tea helps with starting.", "sources": [
            next(x["id"] for x in s["notes"] if "Tea" in x["text"])]} for s in json.loads(prompt)["sections"]]}
    sid = finish(d, more=["overviews"])
    had = ctl.section_overview(cid) is not None
    ctl.delete_session(sid)
    t.ok("deleted", texts(ctl, cid) == [line])
    t.ok("derived", had and ctl.section_overview(cid) is None, "a generated overview" if had else "no overview was generated")


def c10(t):
    d, ctl, main, sub = t.driver()
    ids = sections(ctl, "Study")
    cid = ids["Study"]
    ctl.write_journal(BOOKED)
    sub.answers["observations"] = note(BOOKED, "Study")
    sub.block = threading.Event()
    ctl.end_session()
    sid = ctl.current.id
    ctl.approve_processing(sid, {"summary", "observations"})
    time.sleep(0.03)
    ctl.review_job.cancel()
    d.pump()
    t.ok("cancelled", texts(ctl, cid) == [] and ctl.last_commit(sid) is None and ctl.session(sid)["state"] == "ended")
    ctl.return_to_chat(sid)
    ctl.end_session()
    ctl.approve_processing(sid, {"summary", "observations"})
    ctl.return_to_chat(sid)
    sub.block.set()
    d.pump()
    t.ok("late", texts(ctl, cid) == [] and ctl.last_commit(sid) is None and ctl.session(sid)["state"] == "open")
    sub.block = None
    sub.answers["observations"] = [providers.ProviderError("malformed"), note(BOOKED, "Study")]
    first = sub.answers["observations"]
    sub.answers["observations"] = lambda prompt: (first.pop(0) if len(first) > 1 else first[0](prompt))
    ctl.end_session()
    n = len(sub.calls)
    ctl.approve_processing(sid, {"summary", "observations"}, compare=False)
    d.pump()
    p = ctl.processing_for(sid)
    t.ok("partial", p is not None and p.state == "partial" and set(p.results) == {"summary"} and set(p.failed) == {"observations"})
    ctl.retry_processing(sid)
    d.pump()
    t.ok("retry", [c["purpose"] for c in sub.calls[n:]].count("summary") == 1 and texts(ctl, cid) == [BOOKED])
    before = (count(ctl, "session_commits"), texts(ctl, cid))
    ctl = d.reopen()
    ctl.open_session(sid)
    d.pump()
    reviewed = ctl.session(sid)["state"] == "reviewed"
    ctl.continue_session(sid)
    ctl.end_session()                                      # nothing new was said
    d.pump()
    t.ok("restart", reviewed and texts(ctl, cid) == before[1] == [BOOKED] and before[0] == 1, f"{before[0]} commit before the restart")
    ctl.new_session()
    ctl.set_settings(feeling=Feeling.READY)
    ctl.select_context(cid)
    sub.answers["tagging"] = providers.ProviderError("malformed")
    r = d_say(d, "Study again.")
    t.ok("malformed", r and BOOKED not in main.calls[-1]["prompt"] and "background line" not in main.calls[-1]["prompt"])
    main.answers["main"] = [providers.ProviderError("unknown", "timed out"), EMPTY["main"]]
    d_say(d, "Did this arrive?")
    turn = [x for x in ctl.turns() if x["role"] == "user"][-1]
    state = (turn["delivery"], turn["remote_state"])
    ctl.retry(turn["id"])
    d.pump()
    same = main.calls[-1]["prompt"] == main.calls[-2]["prompt"]
    answers = [x for x in ctl.turns() if x["role"] == "assistant"]
    t.ok("unknown", state == ("unanswered", "unknown") and same and len(answers) == 2, f"{state[0]}, {state[1]}")


def d_say(d, text):
    """Sends a message whose call may fail on purpose."""
    ctl = d.ctl
    if ctl.current.route != "remote":
        ctl.set_route("remote")
    ctl.prepare_remote(text)
    if ctl.prepared_helper():
        ctl.approve_helper("session")
    d.pump()
    if ctl.prepared:
        ctl.approve_remote()
        d.pump()
    return True


assert set(CHECKS) == {*corpus.CONTRACTS, "C11"}
