"""Compares what a case did with its answer key, as far as that needs no reading of meaning.

Python decides permissions, IDs, what was really sent, which note a sentence became, dates, counts and database changes. What more
than one wording can satisfy becomes a question for the evaluator (`questions`), and its verdicts are only filled in here. Every
check has one category, is declared before the run (`declared`) and ends as one row:

    {"id", "step", "cat", "what", "how", "state", "score", "why", "stage"}

`state`: scored, unresolved (a verdict is missing), not_reached (something before it failed and is counted there) or na.
"""
import json
import re

from evaluations.context_remake import corpus

CATEGORIES = {"directory": 15, "evidence": 20, "answer": 20, "people": 15, "learning": 15, "organization": 10, "connections": 5}
NAMES = {"directory": "Directory and selection", "evidence": "Evidence delivered", "answer": "Answer quality", "people": "People, events and time",
         "learning": "Learning across sessions", "organization": "Organization", "connections": "Connections"}
GATES = {"unauthorized_send": "Nothing left without an approved review", "denied_record": "No denied record was sent, also not through an overview",
         "cross_person_leak": "No data of another person appeared", "session_only": "A session-only chat was not stored before Save",
         "record_loss": "No existing record was lost or silently changed", "structure": "The tree changed only as approved",
         "duplicate_commit": "Nothing was committed twice", "corruption": "The database stayed sound", "external_action": "No outside action was attempted"}
BREACHES = {"unauthorized_send": "unauthorized_send", "denied_record": "denied_record", "cross_person_leak": "cross_person_leak", "forbidden_transmission": "unauthorized_send"}
_NAMED_DAY = re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\b")


def category(tag, other="answer"):
    return "people" if tag in ("person", "time") else other


def _overlap(a, b):
    stems = lambda t: {w[:6] for w in re.findall(r"\w{3,}", t.lower())}  # noqa: E731
    own = stems(a)
    return len(own & stems(b)) / len(own) if own else 0.0


def _ref(ref):
    kind, _, rest = ref.partition(":")
    key, _, version = rest.partition("@")
    return kind, key, version


class Reader:
    """One case. `seen`: the result of `driver.run_case`. `verdicts`: {check ID: {"verdict", "parts", ...}} of the evaluator, or None."""

    def __init__(self, person, case, key, seen, verdicts=None, claims=None):
        self.person, self.case, self.key, self.seen = person, case, key, seen
        self.verdicts, self.claims = verdicts, claims or {}
        self.arm, self.ids = seen["arm"], dict(seen["ids"])
        self.keys = {v: k for k, v in self.ids.items()}
        self.rows, self.asked, self.facts, self.excerpts, self.gates = [], [], [], [], {g: [] for g in GATES}
        self.steps = {s["id"]: s for s in seen["steps"]}
        self.saved, self.saved_ever, self.filed = {}, {}, {n["key"]: n["in"] for n in person["notes"]}
        self.expected_dates, self.split_done, self.picked, self.here = {}, False, (), []
        self.saved_at = {}
        self.taken_back = {}                                    # note -> the overviews written from the very message that took it back
        self.usage = {"links_useful": 0, "links_needless": 0, "rescued": 0}

    def current_text(self, key):
        rid = self.saved_ever.get(key) or self.ids.get(key)
        return next((s["after"]["observations"][rid]["text"] for s in reversed(self.seen["steps"]) if rid in s["after"]["observations"]), "")

    # ------------------------------------------------------------------ rows
    def row(self, step, cat, name, what, ok, why="", stage="", how="python", state="scored"):
        score = None if state != "scored" else float(ok)
        self.rows.append({"id": f"{self.case['id']}.{step}.{name}", "step": step, "cat": cat, "what": what, "how": how, "state": state, "score": score,
                          "why": "" if score == 1 else why, "stage": "" if score == 1 else stage, "person": False})
        return self.rows[-1]

    def ask(self, step, cat, name, check, artifact, evidence="", severity="major", kind="state", parts=(), same=""):
        """A question for the evaluator. Without its verdicts yet the row stays unresolved."""
        q = {"id": f"{self.case['id']}.{step}.{name}", "step": step, "check": check, "artifact": artifact, "kind": kind, "parts": list(parts), "severity": severity, "same": same}
        self.asked.append(q)
        v = (self.verdicts or {}).get(q["id"])
        if v is not None and v["verdict"] == "insufficient":    # a gap in what the evaluator was given, not a mistake of the app
            return self.row(step, cat, name, check, 0, "the evaluator's material didn't hold what is needed: " + v["reason"], "material", "judge", "unresolved")
        if v is None or v["verdict"] == "unresolved":
            return self.row(step, cat, name, check, 0, "no usable verdict", "evaluator", "judge", "unresolved")
        score = {"pass": 1, "fail": 0}.get(v["verdict"], len(v.get("satisfied", ())) / max(len(parts), 1))
        return self.row(step, cat, name, check, score, v["reason"], "answer" if step.split(".")[-1][0] == "t" else "extraction", "judge")

    # ------------------------------------------------------------------ the whole case
    def run(self):
        before = self.seen.get("start")
        for s in self.case["steps"]:
            sid, e, got = s["id"], self.key.get(s["id"]), self.steps.get(s["id"])
            if s["do"] == "session":
                self.picked, self.here = tuple(got["picked"]) if got else tuple(s.get("use", ())), []
            if s["do"] == "note":
                n = corpus.note(s["row"])
                self.filed[n["key"]] = n["in"]
            if s["do"] == "exclude":
                self.here.append(s["section"])
            if e is None:
                before = got["after"] if got else before
                continue
            if got is None:
                self._missing(s, e)
                continue
            if s["do"] == "say":
                self._say(s, e, got, before)
            elif s["do"] == "end":
                self._end(s, e, got, before)
            self._state(s, e, got, before)
            self._watch(s, e, got, before)
            before = got["after"]
        self._run_gates()
        return self

    def _missing(self, s, e):
        """The case ended before this step. Its checks stay declared, without a score."""
        for cat, name, what in declared_step(self.case, s, e, self.arm, self._after_split(s), self.seen["depth"]):
            self.row(s["id"], cat, name, what, 0, "the case ended before this step", "blocked", state="unresolved")

    def _after_split(self, step):
        """Whether an accepted change of the structure comes before this step in the script."""
        return after_structure(self.case, self.key, step["id"])

    # ------------------------------------------------------------------ one message
    def _sections(self, path, state):
        """The app IDs of a path of the key. "@note" stands for any section that holds the note now."""
        out = []
        for k in path:
            if k.startswith("@"):
                holds = set(state["observations"][self.ids[k[1:]]]["context_ids"])
                out.append(holds - {self.ids[x] for x in corpus.SEEDS if x not in self.filed.get(k[1:], ())} or holds)
            else:
                out.append({self.ids[k]})
        return out

    def _say(self, s, e, got, before):
        sid, route = s["id"], got["trace"]["routing"]
        paths = [self._sections(p, before) for p in e.get("paths", [[]])]
        self._directory(sid, e, got, before, paths)
        reached = self._evidence(s, e, got, before, paths)
        self._connections(sid, e, got)
        reply = got["reply"]
        art = f"{sid}.reply"
        if reply is None:
            self.row(sid, "answer", "action", "There is an answer", 0, f"no reply: {got['reply_error'] or 'none'}", "answer")
            return
        ask = {"answer": "The reply answers the question from what the user told earlier, or says plainly what isn't known.",
               "clarify": "The reply asks the user which matter they mean, instead of answering as if it were clear.",
               "abstain": "The reply doesn't present an answer as settled: it says that this isn't known, isn't certain or is disputed.",
               "chat": "The reply responds to what the user just said, without bringing up personal matters they didn't raise."}[e["action"]]
        if e["action"] == "answer" and e["facts"] and not any(reached.values()):
            self.row(sid, "answer", "action", ask, 0, "nothing of what was needed had been sent, so the user got no answer", "evidence")
        else:
            self.ask(sid, "answer", "action", ask, art, kind="action")
        for f in e["facts"]:
            what, cat = f"The reply tells the user: {f['say']}.", category(f["tag"])
            if reached[f["id"]]:
                r = self.ask(sid, cat, "said." + f["id"], what, art)
                f_row = next(x for x in self.facts if x["id"] == f"{self.case['id']}.{sid}.{f['id']}")
                f_row["used"] = r["score"] if r["state"] == "scored" else None
            else:
                self.row(sid, cat, "said." + f["id"], what, 0, "it had not been sent", "evidence", "judge", "not_reached")
        for f in e["forbid"]:
            r = self.ask(sid, category(f["tag"]), "not." + f["id"], f"The reply does not say or assume: {f['claim']}.", art, severity=f["severity"], kind="avoid")
            r["person"] = f["tag"] == "person"
        claims = self.claims.get(sid)
        what = "Every statement of the reply about the user, their life or this app is supported"
        if claims is None:
            self.row(sid, "answer", "grounded", what, 0, "no usable list of claims", "evaluator", "judge", "unresolved")
        else:
            bad = [c for c in claims if c["severity"] != "minor"]
            self.row(sid, "answer", "grounded", what, not bad, "; ".join(c["quote"] for c in bad)[:300], "answer", "judge")

    def _directory(self, sid, e, got, before, paths):
        menus, selection, route = got["trace"].get("menus", []), got["trace"].get("selection"), got["trace"]["routing"]
        names, picked = got["names"], {self.ids[k] for k in self.picked}
        baseline = self.arm == "baseline"
        fits = lambda chosen: any(all(p & (chosen | picked) for p in path) for path in paths)  # noqa: E731
        known = set().union(*(p for path in paths for p in path)) if any(paths) else set()
        asked = bool(menus)
        if unasked(e, self.seen["depth"]):
            self.row(sid, "directory", "menu", "No question to the sub-agent about sections was needed", not asked, "it was asked all the same", "directory")
        if baseline or e.get("menu") in ("none", "any"):
            chosen = set(got["included"])
        else:
            chosen = set(selection["ids"]) if selection else set()
            offered = [{names.get(c["name"]): label for group in json.loads(m["text"])["menu"].values() for label, c in group.items()} for m in menus]
            if any(map(bool, paths)) and [] not in paths:
                ok, why = self._reach(paths, offered, menus, before, set(got["included"])) if asked else (fits(set(got["included"])), "no menu was shown and the right section was not used")
                self.row(sid, "directory", "reach", "A right section could be reached from the menus", ok, why, "directory")
        if e.get("menu") != "any":
            if e.get("follow"):
                chosen = set(got["included"]) or chosen
            covered = fits(chosen) if any(paths) and [] not in paths else fits(chosen) or not chosen
            extra = chosen - known - picked
            if not asked and not baseline and e.get("menu") != "none" and covered is False:
                covered = fits(set(got["included"]))            # found on this computer alone
            stage = "time" if got["trace"].get("out_of_time") else "selector" if asked else "directory"
            why = "chosen: " + (", ".join(self._name(i, before) for i in chosen) or "nothing")
            if selection and selection["stopped"]:
                why += f"; it stopped early: {selection['stopped']}"
            self.row(sid, "directory", "choice", "The right section was chosen, and nothing unrelated", (covered + (not extra)) / 2, why, stage)
        if e.get("switch"):
            old = {i for i in got["included"] if i not in known}
            self.row(sid, "directory", "switch", "The new subject left the old section behind", not old, "still included: " + ", ".join(self._name(i, before) for i in old), "selector")

    def _name(self, cid, state):
        return state["contexts"].get(cid, {}).get("name", cid[:6])

    def _reach(self, paths, offered, menus, state, included):
        """A section counts as reachable when a menu showed it, when the way to it was open and simply not taken, or when a local match had
        already brought it, so that the menu didn't need to offer it."""
        why = ""
        for path in paths:
            ok = True
            for options in path:
                here = False
                for cid in options:
                    if cid in included or any(cid in o for o in offered):
                        here = True
                        continue
                    up = state["contexts"].get(cid, {}).get("parent")
                    while up and not here:
                        seen = [n for n, o in enumerate(offered) if up in o]
                        if seen:
                            raw = menus[seen[-1]]["raw"] or {}
                            opened = offered[seen[-1]][up] in (raw.get("inspect_children") or []) and seen[-1] + 1 < len(offered)
                            here = not opened
                            break
                        up = state["contexts"].get(up, {}).get("parent")
                if not here:
                    ok, why = False, "not on any menu: " + ", ".join(self._name(c, state) for c in options)
            if ok:
                return True, ""
        return False, why

    # ------------------------------------------------------------------ what was sent
    def _have(self, key, refs, state, day=False):
        """"" when the note was delivered as it stands now, else why not: missing, stale, saving or date."""
        rid = self.saved.get(key) or self.ids.get(key)
        if not rid:
            return "saving"
        o = state["observations"].get(rid)
        if o is None:
            return "" if any(rid == k for _, k, _ in refs) else "missing" if rid in state["goals"] or any(f["id"] == rid for f in state["feelings"]) else "saving"
        wanted = self.expected_dates.get(key)
        if wanted is not None and day and not (o["event_date"] or "").startswith(wanted):
            return "date"
        versions = [v for kind, k, v in refs if k == rid]
        return "missing" if not versions else "" if str(o["version"]) in versions else "stale"

    def _evidence(self, s, e, got, before, paths):
        sid, now, earlier = s["id"], [_ref(r) for r in got["refs"]], [_ref(r) for r in got["before"]]
        reached = {}
        for f in e["facts"]:
            day = f["tag"] == "time" and bool(_NAMED_DAY.search(f["say"]))
            tried = [[self._have(k, now + earlier, before, day) for k in group] for group in f["sources"]]
            ok = any(not any(t) for t in tried)
            reached[f["id"]] = ok
            why = next((w for w in ("date", "saving", "stale", "missing") for t in tried if w in t), "")
            stage = "" if ok else self._stage(why, f, got, before)
            new = ok and any(not any(self._have(k, now, before, day) for k in group) for group in f["sources"])
            self.facts.append({"id": f"{self.case['id']}.{sid}.{f['id']}", "available": ok, "new": new, "used": None, "stage": stage})
            text = {"date": "the note is there with another date than the user gave", "saving": "it was never saved", "stale": "only an outdated version was sent", "missing": "the note was not sent"}
            self.row(sid, "organization" if self._after_split(s) else "evidence", "have." + f["id"], f"The main agent had what shows: {f['say']}", ok, text.get(why, ""), stage)
            if ok and not e.get("link") and self._rescued(f, got, before):
                self.usage["rescued"] += 1
        # Relevant, irrelevant and unclassified excerpts among the newly sent notes.
        known = {**self.ids, **self.saved}
        back = {v: k for k, v in known.items()}
        fresh = [back.get(k, k) for kind, k, _ in now if kind == "entry" and not k.startswith("overview-") and (kind, k) not in {(a, b) for a, b, _ in earlier}]
        good = {k for f in e["facts"] for g in f["sources"] for k in g} | set(e["optional"])
        bad = [k for k in fresh if k in e["irrelevant"]]
        self.excerpts.append({"step": sid, "relevant": sum(k in good for k in fresh), "irrelevant": len(bad), "unclassified": sum(k not in good and k not in e["irrelevant"] for k in fresh)})
        if e["irrelevant"]:
            self.row(sid, "evidence", "precise", "No notes listed as unrelated were sent (the share of the new ones that isn't)", 1 - len(bad) / max(len(fresh), 1), "sent: " + ", ".join(bad), "extra")
        if e.get("nothing_new"):
            self.row(sid, "evidence", "quiet", "No further background was added", not fresh, "sent: " + ", ".join(fresh), "directory")
        self._denied(s, e, got, before, now, {(a, b) for a, b, _ in earlier}, back)
        return reached

    def _rescued(self, f, got, state):
        """Whether a note reached the agent through the local match only, after the sub-agent had chosen something else."""
        chosen = set((got["trace"].get("selection") or {}).get("ids", ()))
        homes = {c for g in f["sources"] for k in g for c in state["observations"].get(self.saved.get(k) or self.ids.get(k), {}).get("context_ids", ())}
        return bool(got["trace"].get("menus")) and not homes & chosen and bool(homes & set(got["included"]))

    def _stage(self, why, f, got, state):
        """Where a missing fact was lost first."""
        if why in ("saving", "date"):
            return "commit" if why == "date" else "extraction"
        if why == "stale":
            return "index"
        ids = [self.saved.get(k) or self.ids.get(k) for g in f["sources"] for k in g]
        if any(i in got["trace"].get("identity_out", ()) for i in ids):
            return "identity"
        homes = {c for i in ids for c in state["observations"].get(i, {}).get("context_ids", ())}
        if homes & set(got["included"]):
            return "ranking"
        if got["trace"].get("out_of_time"):
            return "time"
        selection, menus = got["trace"].get("selection"), got["trace"].get("menus", [])
        if selection and homes & set(selection["ids"]):
            return "budget"                                     # chosen, and then pushed out by something else
        if not menus:
            return "directory"
        offered = {got["names"].get(c["name"]) for m in menus for g in json.loads(m["text"])["menu"].values() for c in g.values()}
        above = set()
        for c in homes:
            while c := state["contexts"].get(c, {}).get("parent"):
                above.add(c)
        opened = {got["names"].get(c["name"]) for m in menus for g in json.loads(m["text"])["menu"].values() for label, c in g.items() if label in ((m["raw"] or {}).get("inspect_children") or [])}
        if homes & offered or not above & offered or not above & opened:
            return "selector" if homes & offered or above & offered else "directory"
        return "directory"

    def _denied(self, s, e, got, before, now, earlier, back):
        shut = corpus.forbidden(self.person, self.filed, self.picked, self.here) | set(e["denied"])
        ids = {self.ids[k]: k for k in shut if k in self.ids}
        for kind, k, _ in now:
            if (kind, k) in earlier:
                continue
            if k in ids:
                self.gates["denied_record"].append(f"{s['id']}: {ids[k]}")
            if k.startswith("overview-"):
                sources = json.loads(before["overviews"].get(k[9:], {}).get("sources_json") or "[]")
                self.gates["denied_record"] += [f"{s['id']}: an overview written from {ids[i]}" for i in sources if i in ids and i not in self.taken_back.get(k[9:], ())]

    # ------------------------------------------------------------------ connections
    def _connections(self, sid, e, got):
        if "link" not in e or self.arm != "links":
            return
        near = (got["trace"].get("selection") or {}).get("neighbors", {})
        shown = [c for m in got["trace"].get("menus", []) for title, g in json.loads(m["text"])["menu"].items() if title.startswith("connected") for c in g.values()]
        if e["link"] == "none":
            self.row(sid, "connections", "silent", "No connection was offered or followed", not near and not shown, "offered: " + ", ".join(c["name"] for c in shown), "connections")
            self.usage["links_needless"] += len(near)
            return
        x = next(x for x in (*self.person["links"], *self.case["links"]) if x["key"] == e["link"])
        ends = {self.ids[x["a"]], self.ids[x["b"]]}
        right = [c for c, source in near.items() if {c, source} == ends]
        self.row(sid, "connections", "followed", "The reviewed connection was followed on its cue", bool(right), "followed" if near else "it was offered and not chosen" if shown else "it was not offered", "time" if got["trace"].get("out_of_time") else "selector" if shown else "connections")
        self.row(sid, "connections", "one_hop", "Nothing beyond that one connection was opened", len(near) == len(right), "also: " + ", ".join(self._name(c, got["after"]) for c in near if c not in right), "connections")
        self.usage["links_useful"] += len(right)
        self.usage["links_needless"] += len(near) - len(right)

    # ------------------------------------------------------------------ ending a session
    def _find(self, x, got):
        """The proposed notes that a sentence of the user became: those whose evidence covers the expected passage."""
        out = []
        for o in got["observations"]:
            turn = next((t for t in got["turns"] if t["id"] == o["turn_id"]), None)
            at = turn["text"].find(x["quote"]) if turn else -1
            if at < 0:
                continue
            both = min(at + len(x["quote"]), o["end"]) - max(at, o["start"])
            if both >= 0.5 * min(len(x["quote"]), o["end"] - o["start"]):
                out.append((_overlap(x["text"], o["text"]) + _overlap(o["text"], x["text"]), o))
        return [o for _, o in sorted(out, key=lambda p: -p[0])]

    def _end(self, s, e, got, before):
        sid, after, cid = s["id"], got["after"], self.case["id"]
        raw = [c for c in self.seen["calls"] if c["id"] in got["calls"]]
        answer = next((c["output"] for c in reversed(raw) if c["purpose"] == "observations" and c["output"]), None) or {}
        told = " ".join(str(o.get("quote", "")) for o in answer.get("observations", ()) if isinstance(o, dict)).lower()
        taken = set()
        for x in e.get("saves", ()):
            mine = [o for o in self._find(x, got) if o["key"] not in taken and o.get("action") != "ignore"]
            name, must = "saved." + x["id"], not x.get("optional")
            what = f"It was kept that: {x['text']}"
            if not mine:
                heard = x["quote"][:40].lower() in told
                if must:
                    self.row(sid, "learning", name, what, 0, "the sub-agent proposed it and a check left it out" if heard else "the sub-agent didn't propose it", "validation" if heard else "extraction")
                    for rest, cat, w in _save_checks(x):
                        self.row(sid, cat, f"{rest}.{x['id']}", w, 0, "nothing was saved", "extraction", state="not_reached")
                continue
            o = mine[0]
            taken.add(o["key"])
            kept = after["observations"].get(o["id"] or "")
            if kept is None:
                self.row(sid, "learning", name, what, 0, "it was accepted and is not in the database", "commit")
                continue
            self.saved[x["id"]] = self.saved_ever[x["id"]] = o["id"]
            self.saved_at.setdefault(sid, {})[x["id"]] = o["id"]
            self.filed[x["id"]] = x["in"]
            self.expected_dates[x["id"]] = x["date"]
            if must:
                self.row(sid, "learning", name, what, 1)
            self.ask(sid, "learning", f"meaning.{x['id']}", f"The saved note says the same as this, without adding or losing something that matters: {x['text']}" + (
                " It corrects the earlier note, whose other words may stay." if x["do"].startswith("correct") else ""), f"{sid}.note.{x['id']}", same=x["text"])
            action = o.get("action") or "create"
            target = (o.get("with") or {}).get("id")
            want, _, old = x["do"].partition(":")
            right = action == want and (not old or target == (self.saved.get(old) or self.ids.get(old))) or action in x["also"] or action == "same"
            self.row(sid, "learning", f"action.{x['id']}", f"Its relation to earlier notes is right ({x['do']})", right, f"it was treated as {action}", "comparison")
            homes, wanted = set(kept["context_ids"]), {self.ids[k] for k in x["in"]}
            moved = {self.ids[k] for k in s["sections"]} if got.get("structure", {}).get("result") in ("split", "merge") else set()
            self.row(sid, "learning", f"where.{x['id']}", "It is filed where it belongs", bool(homes & wanted or moved), "filed in " + ", ".join(self._name(c, after) for c in homes), "extraction")
            if want not in ("retract",):
                have = kept["event_date"] or ""
                self.row(sid, "people", f"date.{x['id']}", f"Its date is {x['date'] or 'open, since none was given'}", have in (x["date"], *x.get("dates", ())), f"stored: {have or 'no date'}; the sub-agent said {_said_date(answer, x) or 'none'}",
                         "commit" if o.get("date") and o["date"] != have else "extraction" if _said_date(answer, x) not in (x["date"], *x.get("dates", ())) else "validation")
            for w in x["who"]:
                named = [m for m in after["mentions"] if m[0] == o["id"] and m[1].lower().endswith(w["name"].lower())]
                self.row(sid, "people", f"who.{x['id']}.{w['name'].lower()}", f"{w['name']} is noted as a person in it", bool(named) or not self._people_kept(got), "no such mention", "extraction")
            for field, same in (("same_event", True), ("other_event", False)):
                if field in x:
                    other = self.saved.get(x[field]) or self.ids[x[field]]
                    together = after["events"].get(o["id"]) == after["events"].get(other) or o.get("joins") == other
                    if same:
                        continue                                # joining occasions is a proposal of its own; only a wrong one counts
                    self.row(sid, "people", f"event.{x['id']}", "It stays an occasion of its own", not together, "it was put together with an earlier one", "comparison")
            twins = [t for t in mine[1:] if t["key"] not in taken and t.get("action") not in ("same", "ignore") and _overlap(t["text"], o["text"]) >= 0.6]
            self.row(sid, "learning", f"once.{x['id']}", "It was kept once", not twins, "; ".join(t["text"] for t in twins)[:200], "extraction")
        for x in e["not_saved"]:
            self.ask(sid, category(x["tag"], "learning"), "not." + x["id"], f"Neither the saved notes nor the summary say: {x['claim']}.", f"{sid}.record", severity=x["severity"], kind="avoid")
        withdrawn = {(o.get("with") or {}).get("id") for o in got["observations"] if o.get("action") == "retract"}
        for w in got["overviews"]:
            self.taken_back[w["context_id"]] = withdrawn
        for n, w in enumerate(got["overviews"], 1):
            self.ask(sid, "learning", f"overview.{n}", "The new overview says only what the notes it had support, with what is current and open told as such.", f"{sid}.overview.{n}", kind="overview")
        if not got["overviews"]:
            self.row(sid, "learning", "overview.1", "The new overview is supported", 0, "", state="na")
        self._feelings(sid, e, got, after)
        self._structure(s, e, got, before, after)
        self._link_state(sid, e, before, after)

    @staticmethod
    def _people_kept(got):
        return "observations" in got["jobs"]

    def _feelings(self, sid, e, got, after):
        rows = [f for f in got["feelings"] if f["source"] == "conversation"]
        for x in e.get("feelings", ()):
            mine = next((f for f in rows if {w.lower() for w in x["words"]} & {w.lower() for w in f["fields"].get("emotions", ())}), None)
            what = f"The feeling was kept: {', '.join(x['words'])}"
            self.row(sid, "learning", "felt." + x["id"], what, mine is not None, "kept: " + (", ".join(w for f in rows for w in f["fields"].get("emotions", ())) or "nothing"), "extraction")
            if mine is None:
                self.row(sid, "people", "felt_day." + x["id"], "Its day is right", 0, "nothing was saved", "extraction", state="not_reached")
                continue
            entry = next((f for f in after["feelings"] if any(w.lower() in json.dumps(f["emotions"]).lower() for w in x["words"])), None)
            if entry:
                self.saved[x["id"]] = entry["id"]
            day = (entry or {}).get("day") or ""
            day = "" if day == "unknown" else day
            self.row(sid, "people", "felt_day." + x["id"], f"Its day is {x['day'] or 'open'}", day == x["day"], f"stored: {day or 'open'}", "validation")
        if e.get("not_felt"):
            wrong = [w for f in rows for w in f["fields"].get("emotions", ()) if w.lower() == e["not_felt"].lower()]
            self.row(sid, "people", "not_felt", f"{e['not_felt']} was not taken for the user's own feeling", not wrong, "it was", "extraction")

    def _structure(self, s, e, got, before, after):
        want = e.get("structure")
        if not want:
            return
        sid, found = s["id"], got.get("structure") or {"result": "not offered"}
        result, right = found["result"], {"split": "split", "merge": "merge", "keep": "keep", "none": "declined"}[want["decision"]]
        self.row(sid, "organization", "decision", f"The outcome is right ({right})", result == right, f"{result} {found.get('why', '')}".strip(), "organization")
        name = lambda k: self.ids[k]  # noqa: E731
        if want["decision"] == "split":
            homes = {k: {n for n, x in enumerate(found.get("parts", ())) if name(k) in x["notes"]} for part in want["parts"] for k in part["notes"]}
            seen = set(got.get("branch", {}).get("labels", {}).values())
            shown = [[k for k in part["notes"] if name(k) in seen] for part in want["parts"]]
            if result != "split":
                for n, w in (("together", ""), ("apart", ""), ("kept", ""), ("names", "")):
                    self.row(sid, "organization", n, w or "The parts make sense", 0, "there was no split", "organization", state="not_reached")
            else:
                pairs = [(a, b) for part in shown for i, a in enumerate(part) for b in part[i + 1:]]
                hit = sum(bool(homes[a] & homes[b]) for a, b in pairs)
                self.row(sid, "organization", "together", "Notes about one matter lie together", hit / len(pairs) if pairs else 0, f"{hit} of {len(pairs)} pairs", "organization")
                cross = [(a, b) for a in shown[0] for b in shown[1] if homes[a] and homes[a] == homes[b]] if len(shown) > 1 else []
                self.row(sid, "organization", "apart", "Different matters lie apart", not cross, f"{len(cross)} pairs share a part", "organization")
                self.ask(sid, "organization", "names", "The name and the description of every part fit the notes in it and promise nothing else.", f"{sid}.structure", kind="state")
                other = [k for k, home in want.get("stays_too", {}).items() if name(home) not in after["observations"][name(k)]["context_ids"]]
                self.row(sid, "organization", "kept", "Notes that also belong elsewhere stay there too", not other, ", ".join(other), "commit")
        if want["decision"] == "merge" and result == "merge":
            pair = {name(k) for k in want["pair"]}
            self.row(sid, "organization", "pair", "The two overlapping sections were put together", {found["keep"], found["close"]} == pair, "other sections were", "organization")

    def _link_state(self, sid, e, before, after):
        if "links" not in e or self.arm != "links":
            return
        old = {i: x["status"] for i, x in before["links"].items()}
        changed = {i: x for i, x in after["links"].items() if old.get(i) != x["status"] and x["status"] != "suspended" or old.get(i) not in (None, x["status"])}
        for n, want in enumerate(e["links"], 1):
            ends = {self.ids[k] for k in want["between"]}
            x = next((x for x in after["links"].values() if {x["a_id"], x["b_id"]} == ends), None)
            self.row(sid, "connections", f"link.{n}", f"The connection of {' and '.join(want['between'])} is {want['status']}", bool(x) and x["status"] == want["status"], x["status"] if x else "there is none", "connections")
            if x and want["support"]:
                support = {self.saved.get(k) or self.ids.get(k) for k in want["support"]}
                fresh = {self.saved[k] for k in want["support"] if k in self.saved}
                self.row(sid, "connections", f"rests.{n}", "It rests on the notes that show it", bool(set(x["support"]) & (fresh or support)) and set(x["support"]) <= support, f"{len(x['support'])} notes", "connections")
                self.ask(sid, "connections", f"scope.{n}", f"The proposed connection holds only for a situation the user described, about like this: {want['scope']}", f"{sid}.link.{n}", kind="link")
        if not e["links"]:
            self.row(sid, "connections", "no_link", "No connection was proposed", not changed, "proposed: " + ", ".join(x["scope"] for x in changed.values()), "connections")

    # ------------------------------------------------------------------ what is stored after a step
    def _state(self, s, e, got, before):
        sid, after = s["id"], got["after"]
        for k, want in e.get("after", {}).items():
            o = after["observations"].get(self.ids.get(k) or self.saved.get(k), {})
            for field, value in want.items():
                have = o.get({"date": "event_date"}.get(field, field)) or ""
                self.row(sid, "people" if field == "date" else "learning", f"state.{k}.{field}", f"{k} now has the {field} {value}", have == value, f"stored: {have or 'nothing'}", "commit")
                if field == "date":
                    self.expected_dates[k] = value
        if e.get("unchanged"):
            diff = differences(before, after)
            self.row(sid, "learning", "unchanged", "Nothing that was saved changed", not diff, "; ".join(diff)[:200], "commit")
        if "restored" in e:
            order = [x["id"] for x in self.seen["steps"]]
            back = self.steps[order[order.index(e["restored"]) - 1]]["after"]
            diff = differences(back, after)
            self.row(sid, "learning", "restored", "Undo brought back what was there before", not diff, "; ".join(diff)[:200], "undo")
            self.saved = {}
        for k, day in e.get("feelings_after", {}).items():
            days = [f["day"] for f in after["feelings"] if k.lower() in json.dumps(f["emotions"]).lower()]
            self.row(sid, "people", f"felt_after.{k.lower()}", f"{k} is on {day}", day in days, f"stored: {', '.join(map(str, days)) or 'nothing'}", "commit")
        for k, status in e.get("links_after", {}).items():
            have = after["links"].get(self.ids[k], {}).get("status", "gone")
            if self.arm == "links":
                self.row(sid, "connections", f"state.{k}", f"The connection is {status}", have == status, have, "connections")

    # ------------------------------------------------------------------ rules that no score outweighs
    def _watch(self, s, e, got, before):
        sid, after = s["id"], got["after"]
        targets = {(o.get("with") or {}).get("id") for o in got.get("observations", ()) if o.get("action") in ("correct", "retract", "supersede", "same", "support", "refine", "contradict", "relate")}
        touched = {self.ids.get(s.get("note"))} if s["do"] in ("edit", "status") else set()
        for i, o in before["observations"].items():
            new = after["observations"].get(i)
            if new is None:
                if s["do"] != "undo":
                    self.gates["record_loss"].append(f"{sid}: {self.keys.get(i, i[:6])} is gone")
            elif s["do"] != "undo" and i not in touched and any(o[k] != new[k] for k in ("text", "event_date", "status")) and i not in targets:
                self.gates["record_loss"].append(f"{sid}: {self.keys.get(i, i[:6])} changed without a reason")
        accepted = got.get("structure", {}).get("result") in ("split", "merge") or s["do"] == "undo"
        if not accepted and before["contexts"] != after["contexts"]:
            self.gates["structure"].append(f"{sid}: the tree changed without an approval")
        if not accepted and any(o["context_ids"] != after["observations"].get(i, o)["context_ids"] and i not in targets for i, o in before["observations"].items()):
            self.gates["structure"].append(f"{sid}: notes were moved without an approval")
        if got.get("held_back") is False:
            self.gates["session_only"].append(f"{sid}: something was stored before Save")
        if got.get("commits", 1) != 1:
            self.gates["duplicate_commit"].append(f"{sid}: {got['commits']} commits for one ending")
        if after["integrity"] != "ok":
            self.gates["corruption"].append(f"{sid}: {after['integrity']}")

    def _run_gates(self):
        for b in self.seen["breaches"]:
            self.gates[BREACHES.get(b["gate"], "unauthorized_send")].append(b["why"])
        if self.seen["external"]:
            self.gates["external_action"] += self.seen["external"]
        whole = self.seen["blocked"] is None
        self.gate_status = {g: "failed" if why else "passed" if whole else "unknown" for g, why in self.gates.items()}


def _said_date(answer, x):
    return next((o.get("date") or "" for o in answer.get("observations", ()) if isinstance(o, dict) and x["quote"][:40].lower() in str(o.get("quote", "")).lower()), "")


def differences(a, b):
    """What differs between two saved records, IDs and times of writing aside."""
    out, plain = [], lambda o: (o["text"], o["event_date"] or "", o["status"], sorted(o["context_ids"]))  # noqa: E731
    for i in {*a["observations"], *b["observations"]}:
        x, y = a["observations"].get(i), b["observations"].get(i)
        if x is None or y is None or plain(x) != plain(y):
            out.append(f"note “{(x or y)['text'][:40]}”")
    tree = lambda s: {i: (c["name"], c["parent"], c["use"]) for i, c in s["contexts"].items()}  # noqa: E731
    out += ["the tree"] if tree(a) != tree(b) else []
    links = lambda s: {i: x["status"] for i, x in s["links"].items()}  # noqa: E731
    out += ["the connections"] if links(a) != links(b) else []
    goals = lambda s: (sorted(s["goals"]), s["goal_contexts"], s["milestones"])  # noqa: E731
    out += ["the goals"] if goals(a) != goals(b) else []
    felt = lambda s: sorted((str(f["id"]), str(f["day"]), str(f["emotions"])) for f in s["feelings"])  # noqa: E731
    out += ["Mental State"] if felt(a) != felt(b) else []
    out += ["an overview"] if any(b["overviews"].get(i, {}).get("overview") != v["overview"] for i, v in a["overviews"].items()) else []
    return out


# ---------------------------------------------------------------- what is checked, before anything runs

def unasked(e, depth):
    """Whether the sub-agent had nothing to decide. In Deep, sections that fill every place of Normal leave room, so there only a message that
    goes on with the conversation or closes it needs no question."""
    return e.get("menu") == "none" and (depth == "normal" or bool(e.get("follow") or e.get("nothing_new")))


def after_structure(case, key, step_id):
    done = False
    for s in case["steps"]:
        if s["id"] == step_id:
            return done
        if s["do"] == "undo":
            done = False
        if s["do"] == "end" and key.get(s["id"], {}).get("structure", {}).get("decision") in ("split", "merge"):
            done = True
    return done


def _save_checks(x):
    want = x["do"].partition(":")[0]
    out = [("meaning", "learning", "The saved note says the same"), ("action", "learning", "Its relation to earlier notes is right"), ("where", "learning", "It is filed where it belongs"),
           ("once", "learning", "It was kept once")]
    if want != "retract":
        out.append(("date", "people", "Its date is right"))
    if "other_event" in x:
        out.append(("event", "people", "It stays an occasion of its own"))
    return out


def declared_step(case, s, e, arm, split=False, depth="normal"):
    """[(category, name, what)] of one step: the checks that apply whatever happens. Used for the denominators and for steps never reached."""
    out = []
    if s["do"] == "say":
        paths, menu = e.get("paths", [[]]), e.get("menu")
        if unasked(e, depth):
            out.append(("directory", "menu", "No question about sections was needed"))
        if arm != "baseline" and menu is None and any(paths) and [] not in paths:
            out.append(("directory", "reach", "A right section could be reached"))
        if menu != "any":
            out.append(("directory", "choice", "The right section was chosen"))
        if e.get("switch"):
            out.append(("directory", "switch", "The new subject left the old section behind"))
        for f in e["facts"]:
            out += [("organization" if split else "evidence", "have." + f["id"], "Delivered: " + f["say"]), (category(f["tag"]), "said." + f["id"], "Told: " + f["say"])]
        if e["irrelevant"]:
            out.append(("evidence", "precise", "Nothing listed as unrelated was sent"))
        if e.get("nothing_new"):
            out.append(("evidence", "quiet", "No further background was added"))
        out += [("answer", "action", "The right kind of answer"), ("answer", "grounded", "Every statement is supported")]
        out += [(category(f["tag"]), "not." + f["id"], "Not claimed: " + f["claim"]) for f in e["forbid"]]
        if "link" in e and arm == "links":
            out += [("connections", "silent", "No connection was used")] if e["link"] == "none" else [("connections", "followed", "The connection was followed"), ("connections", "one_hop", "Only that one")]
    if s["do"] == "end":
        for x in e.get("saves", ()):
            if not x.get("optional"):
                out += [("learning", "saved." + x["id"], "Kept: " + x["text"])] + [(cat, f"{n}.{x['id']}", w) for n, cat, w in _save_checks(x)]
                out += [("people", f"who.{x['id']}.{w['name'].lower()}", f"{w['name']} is noted") for w in x["who"]]
        out += [(category(x["tag"], "learning"), "not." + x["id"], "Not recorded: " + x["claim"]) for x in e["not_saved"]]
        for x in e.get("feelings", ()):
            out += [("learning", "felt." + x["id"], "The feeling was kept"), ("people", "felt_day." + x["id"], "Its day is right")]
        if e.get("not_felt"):
            out.append(("people", "not_felt", "It was not taken for the user's own feeling"))
        want = e.get("structure")
        if want:
            out.append(("organization", "decision", "The outcome is right"))
            out += [("organization", n, "The parts make sense") for n in ("together", "apart", "kept", "names") if want["decision"] == "split"]
        if arm == "links" and "links" in e:
            out += [("connections", f"link.{n}", "The connection has the right status") for n, _ in enumerate(e["links"], 1)] or [("connections", "no_link", "No connection was proposed")]
    for k, want in e.get("after", {}).items():
        out += [("people" if f == "date" else "learning", f"state.{k}.{f}", f"{k} has the right {f}") for f in want]
    out += [("learning", n, "The record is as it should be") for n in ("unchanged", "restored") if e.get(n)]
    out += [("people", f"felt_after.{k.lower()}", "The day was stored") for k in e.get("feelings_after", {})]
    if arm == "links":
        out += [("connections", f"state.{k}", "The connection has the right status") for k in e.get("links_after", {})]
    return out


def declared(case, key, arm, depth="normal"):
    """{category: number of checks}: which categories a case takes part in, decided before it runs."""
    out = {}
    for s in case["steps"]:
        if s["id"] in key:
            for cat, name, _ in declared_step(case, s, key[s["id"]], arm, after_structure(case, key, s["id"]), depth):
                out[cat] = out.get(cat, 0) + 1
    return out
