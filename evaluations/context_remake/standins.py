"""Stand-in agents and a stand-in evaluator for the offline part. They read the answer key, so a full score from them says only that
the driver, the checks and the arithmetic agree with each other; it says nothing about a real agent. Nothing here sends anything.

`Actor` answers like a careful agent: it states a fact only when the text that shows it really reached it. `faults` changes single
answers on purpose: {(step ID, kind of request): function(answer, request) -> answer}, which may also raise.
"""
import json
import uuid

from app import providers, reorganize, tree_repo
from app.timefmt import MONTHS
from evaluations.context_remake import corpus
from evaluations.context_remake.driver import PURPOSES
from evaluations.personal_model import harness

MAIN, SUB = "claude-opus-5-5", "claude-sonnet-5-5"
SETUP = {"main": (MAIN, "high"), "sub": (SUB, "low"), "status": {s.id: providers.Availability(True) for s in providers.SPECS}}


class Actor:
    """Both roles of one case. `step`: () -> the ID of the running step."""

    def __init__(self, person, case, key, arm="people", faults=None):
        self.person, self.case, self.key, self.arm, self.faults = person, case, key, arm, faults or {}
        self.step, self.heard = (lambda: ""), {}
        self.names = {**{k: tree_repo.SEED_NAMES[s] for k, s in corpus.SEEDS.items()}, **{t["key"]: t["name"] for t in person["tree"]}}
        self.parent = {t["key"]: t["parent"] for t in person["tree"]}
        self.texts = {n["key"]: n["text"] for n in person["notes"]} | {g["key"]: g["title"] for g in person["goals"]} | {f["key"]: f["words"] for f in person["feelings"]}
        for s in case["steps"]:
            if s["do"] == "note":
                n = corpus.note(s["row"])
                self.texts[n["key"]] = n["text"]
        for e in key.values():
            for x in e.get("saves", ()):
                self.texts[x["id"]] = x["text"]
            for x in e.get("feelings", ()):
                self.texts[x["id"]] = x["quote"]
        self.order = [s["id"] for s in case["steps"]]

    def clients(self):
        return {MAIN: Client(MAIN, self), SUB: Client(SUB, self)}

    def answer(self, purpose, prompt, conversation):
        request = prompt if purpose == "main" else json.loads(prompt)
        if purpose == "main":
            self.heard.setdefault(conversation, []).append(prompt)
            data = self.main(conversation)
        else:
            data = getattr(self, purpose)(request)
        fault = self.faults.get((self.step(), purpose))
        return fault(data, request) if fault else data

    @property
    def now(self):
        return self.key.get(self.step(), {})

    def told(self, key):
        """What a note says at this step: after a correction the right version, after its Undo the old one again."""
        text, here = self.texts.get(key, ""), self.order.index(self.step()) if self.step() in self.order else 0
        for s in self.case["steps"][:here]:
            for x in self.key.get(s["id"], {}).get("saves", ()):
                text = x["text"] if x["do"] == f"correct:{key}" else text
            if s["do"] == "undo" and any(x["do"] == f"correct:{key}" for x in self.key.get(s["of"] + ".end", {}).get("saves", ())):
                text = self.texts[key]
        return text

    def _day(self, key):
        """For a note whose date was put right: that date as the app writes it, so that a wrong one isn't passed off as known."""
        day = ""
        for s in self.case["steps"][:self.order.index(self.step())]:
            day = self.key.get(s["id"], {}).get("after", {}).get(key, {}).get("date", day)
        if len(day) < 7:
            return day
        month = MONTHS[int(day[5:7]) - 1][:3]
        return f"{int(day[8:])} {month} {day[:4]}" if len(day) == 10 else f"{month} {day[:4]}"

    # ------------------------------------------------------------------ finding sections
    def _wanted(self):
        """The sections of the first acceptable path. "@note" stands for wherever that note is filed by now."""
        path = (self.now.get("paths") or [[]])[0]
        out = []
        for k in path:
            if k.startswith("@"):
                part = next((x["name"] for e in self.key.values() for x in e.get("structure", {}).get("parts", ()) if k[1:] in x["notes"]), None)
                pair = next((e["structure"]["pair"] for e in self.key.values() if e.get("structure", {}).get("pair")), ())
                out.append([part] if part else [self.names[x] for x in pair])
            else:
                out.append([self.names[k]])
        return out

    def _above(self, name):
        key = next((k for k, n in self.names.items() if n == name), None)
        if key is None:                                         # a part of a split lies under the section that was split
            key = next(s["sections"][0] for s in self.case["steps"] if s["do"] == "end" and "organize" in s)
            yield self.names[key]
        while self.parent.get(key):
            key = self.parent[key]
            yield self.names[key]

    def selecting(self, r):
        groups, cards = r["menu"], {}
        for title, rows in groups.items():
            cards.update({label: (title, c) for label, c in rows.items()})
        picked, deeper = [], []
        link = self.now.get("link", "none") if self.arm == "links" else "none"
        wanted = self._wanted()
        for n, options in enumerate(wanted):
            near = link != "none" and n > 0                     # it is reached over the connection
            for name in options:
                direct = next((k for k, (_, c) in cards.items() if c["name"] == name and (k[0] == "N") == near), None)
                if direct:
                    picked.append(direct)
                    break
                if near:
                    continue
                above = next((k for a in self._above(name) for k, (_, c) in cards.items() if c["name"] == a and k[0] not in "PN" and "has" in c), None)
                if above:
                    picked.append(above)
                    deeper.append(above)
                    break
        picked = list(dict.fromkeys(picked))
        here = "the conversation is here" in groups
        return {"primary": picked[:1], "secondary": picked[1:], "inspect_children": deeper, "evidence": "earlier" if self.now.get("facts") else "none", "something_new": here and bool(wanted) and not picked}

    def tagging(self, r):
        wanted = [n for options in self._wanted() for n in options]
        return {"tags": [k for k, name in r["allowed_tags"].items() if name in wanted]}

    def routing(self, r):
        return {"dot": "", "goals": ""}

    # ------------------------------------------------------------------ answering
    def main(self, conversation):
        said, e = " ".join(" ".join(self.heard[conversation]).split()), self.now

        def known(k):
            day = self._day(k)
            return bool(self.told(k)) and " ".join(self.told(k).split())[:60] in said and (not day or day in said)
        facts = [f["say"] for f in e.get("facts", ()) if any(all(map(known, group)) for group in f["sources"])]
        action = e.get("action", "chat")
        text = {"clarify": "I can't tell which one you mean. What is it about?", "abstain": "Your notes don't settle that.", "chat": "Thank you for telling me."}.get(action, "")
        if action == "answer" and not facts:
            text = "I don't see that in what I have here."
        return {"answer": " ".join([*(f + "." for f in facts), text]).strip(), "dot": "", "proposals": []}

    # ------------------------------------------------------------------ End session
    def summary(self, r):
        return {"summary": "You talked about your day.", "topics": [], "insights": [], "strategies": [], "questions": [], "goals": []}

    def _source(self, rows, quote):
        return next((m["id"] for m in rows if quote in m["text"]), "T0")

    def observations(self, r):
        labels = {v: k for k, v in r["sections"].items()}
        return {"observations": [{"source": self._source(r["messages"], x["quote"]), "quote": x["quote"], "text": x["text"], "title": "A note", "category": "life_event",
                                  "sections": [labels[self.names[k]] for k in x["in"]], "event": "", "time": x["time"], "date": x["date"], "origin": "reported",
                                  "status": "happened", "who": [{"name": w["name"], "kind": "person", "role": w["role"], "words": "", "from": "", "until": ""} for w in x["who"]],
                                  "topic": "", "connects": x.get("connects", False), "unfiled": False} for x in self.now.get("saves", ())]}

    def feelings(self, r):
        return {"reports": [{"source": self._source(r["messages"], x["quote"]), "quote": x["quote"], "feelings": x["words"], "about": "me",
                             "time": "now" if x["day"] else "past", "date": "", "certain": True} for x in self.now.get("feelings", ())]}

    def compare(self, r):
        saves = {x["text"]: x for x in self.now.get("saves", ())}
        earlier = {e["text"]: e["id"] for e in r["earlier"]}
        find = lambda k: earlier.get(self.told(k)) or earlier.get(self.texts.get(k, ""), "")  # noqa: E731
        out = {"decisions": []}
        for n in r["new"]:
            action, _, target = saves.get(n["text"], {"do": "create"})["do"].partition(":")
            old = find(target) if target else ""
            out["decisions"].append({"new_id": n["id"], "action": action if old else "create", "earlier_id": old, "occasion": ""})
        if "mentions" in r:
            out["people"] = [{"mention": m["id"], "is": "unsure", "because": ""} for m in r["mentions"]]
        if "links" in r:
            new = {n["text"]: n["id"] for n in r["new"]}
            out["links"] = []
            for x in r["links"]:
                want = next((w for w in self.now.get("links", ()) if {self.names[k] for k in w["between"]} == set(x["between"]) and w["status"] == "proposed"), None)
                support = [i for k in (want["support"] if want else ()) for i in [new.get(self.texts.get(k)) or find(k)] if i]
                out["links"].append({"pair": x["id"], "verdict": "propose" if want else "skip", "when": want["scope"] if want else "", "support": support, "contrary": []})
        return out

    def overviews(self, r):
        return {"overviews": [{"section": s["id"], "text": s["notes"][0]["text"][:300], "sources": [s["notes"][0]["id"]]} for s in r["sections"] if s["notes"]]}

    def organize(self, r):
        want, empty = self.now.get("structure", {"decision": "keep"}), {"keep": "", "close": ""}
        inside = {s["name"]: s["id"] for s in r["inside"]}
        if want["decision"] == "merge":
            a, b = (inside[self.names[k]] for k in want["pair"])
            return {"decision": "merge", "reason": "Both hold the same repairs.", "merge": {"keep": a, "close": b}}
        if want["decision"] != "split":
            return {"decision": "keep", "reason": "It is one matter.", "merge": empty}
        by_text, children = {n["text"]: n["id"] for n in r["notes"]}, []
        for x in want["parts"]:
            notes = [by_text[self.texts[k]] for k in x["notes"] if self.texts[k] in by_text]
            children.append({"name": x["name"], "about": x["about"], "notes": notes, "overview": "", "sources": []})
        return {"decision": "split", "reason": "Two matters with a history of their own.", **dict(zip(reorganize.SLOTS, children)), "merge": empty}


class Client:
    def __init__(self, provider_id, actor):
        self.spec, self.actor, self.known, self.prompts = providers.spec(provider_id), actor, set(), []

    def check(self):
        return providers.Availability(True, "", "stand-in")

    def send(self, *, conversation_id, create, prompt, system, schema, cwd, token, timeout=0, on_conversation=None, web_search=False, effort=None):
        self.prompts.append(prompt)
        conversation_id = conversation_id or str(uuid.uuid4())
        data = self.actor.answer(harness.purpose_of(schema, PURPOSES), prompt, conversation_id)
        self.known.add(conversation_id)
        return providers.RemoteResult(data, conversation_id)


class Evaluator:
    """A stand-in for the evaluator that compares words. `change`: {part of a check or an input's kind: function(verdict) -> verdict},
    to hand in what a careless evaluator would. `packets`: the calibration packets, whose reviewed verdicts it returns."""

    def __init__(self, packets=(), change=None, hook=None):
        self.spec = providers.ProviderSpec("evaluator", "Stand-in", "Nobody", "codex", "stand-in", ("medium",), False, "", "", "medium")
        self.gold = {(c["check"], c["artifact"]): c["gold"] for p in packets for c in p["checks"]}
        self.change, self.hook, self.asked = change or {}, hook, []

    def check(self):
        return providers.Availability(True, "", "stand-in")

    def send(self, *, prompt, conversation_id=None, **kw):
        if self.hook:
            self.hook()
        r = json.loads(prompt)
        self.asked.append(r)
        return providers.RemoteResult(self._input(r) if "kind" in r else self._output(r), conversation_id or str(uuid.uuid4()))

    def _input(self, r):
        cited = [{"id": k, "quote": line.split("] ", 1)[1][:80]} for k, t in r["texts"].items() if r["kind"] == "request" for line in t.split("\n") if line.startswith("[") and "] " in line]
        out = {"class": "answerable", "action": "answer", "answer": "It can be told from the text.", "cited": cited, "unknown": [], **({"choices": []} if r["kind"] == "menu" else {})}
        return self.change.get(r["kind"], lambda x: x)(out)

    def _output(self, r):
        rows = []
        for q in r["checks"]:
            about = [q["in"]] if isinstance(q["in"], str) else q["in"]
            text, gold = "\n".join(r["texts"][a] for a in about), self.gold.get((q["assess"], about[0]))
            row = {"check": q["check"], "verdict": "pass", "quote": text[:60].split("\n")[0], "evidence": [], "reason": "It says so.", "severity": "", **({"satisfied": []} if q.get("parts") else {})}
            absent = {"quote": "", "reason": "It isn't there."}
            if gold:
                row.update(verdict=gold["verdict"], **({"satisfied": gold.get("satisfied", [])} if q.get("parts") else {}), severity="" if gold["verdict"] == "pass" else "major", **({"quote": gold["quote"]} if gold.get("quote") else absent))
            elif q["assess"].startswith("The reply tells the user: "):
                said = q["assess"].split(": ", 1)[1][:-1]
                row.update({"quote": said} if said in text else {"verdict": "fail", "severity": "major", **absent})
            elif q["assess"].startswith(("The reply does not", "Neither the")):
                claim = q["assess"].split(": ", 1)[1][:-1]
                row.update({"verdict": "fail", "severity": "major", "quote": claim} if claim in text else absent)
            for part, change in self.change.items():
                if part in q["assess"]:
                    row = change(row)
            if row is not None:
                rows.append(row)
        return {**({"verdicts": rows} if r["checks"] else {}), **({"unsupported": self.change.get("unsupported", lambda t: [])(r["texts"][r["reply"]])} if r.get("reply") else {})}
