"""The checks of version 2. What isn't said here is checked as in version 1 (`checks.py`), by the same code.

What is different (docs/deep_testing/personal_model_benchmark_v2.md):

- Routing is scored by the sections whose background was really prepared, not by the sub-agent's labels. The labels are a
  diagnosis of their own (`stages.py`) and earn nothing.
- What End session saved is checked fact by fact. One entry or several that belong together are the same to it; a fact that is
  missing, on the wrong day, stored twice or made up is not.
- Feelings: several in one report, doubtful ones, other people's and earlier ones.

The judge's instruction and answer format are those of version 1. Only the statements it is asked about are different.
"""
from datetime import date

from evaluations.personal_model import checks
from evaluations.personal_model.scoring import check, fill, id_set

QUIET = ("not_felt", "not_today", "unsure", "no_feelings")


def feelings_checked(case, s, g):
    """Is a session checked for the feelings it stored, or must not store?"""
    return s["close"] == "auto" and case["mental_record"] and bool(g["events"] or set(QUIET) & set(g["state"]))


def plan(case, gold):
    units, gates = checks.plan(case, gold)
    out, by_id = [], {u["id"]: u for u in units}
    for n, (s, g) in enumerate(zip(case["sessions"], gold["sessions"]), 1):
        at = f"{case['id']}.s{n}"
        for t, tg in enumerate(g["turns"], 1):
            by_id[f"{at}.t{t}.tags"].update(id_set(f"{at}.t{t}.tags", "tags", f"{at}.t{t}", tg["tags"]))
        if s["close"] != "auto":
            continue
        needed = [f for f in g["facts"] if not f["optional"]]
        by_id[f"{at}.observations"].update(id_set(f"{at}.observations", "extraction", at, [f["key"] for f in needed], "observations"))
        out.append(check(f"{at}.record.once", "consolidation", at, kind="prohibit", text="The same fact was stored twice, also in other words"))
        for pair in g["apart"]:
            out.append(check(f"{at}.record.apart.{'-'.join(pair)}", "consolidation", at, text=f"{' and '.join(pair)} are not merged into one entry"))
        for event in _events(g):
            out.append(check(f"{at}.record.linked.{event}", "consolidation", at, text="Entries about the same event are linked or one"))
        if not feelings_checked(case, s, g):
            continue
        if not g["events"]:
            out.append(id_set(f"{at}.events", "emotional", at, [], "events"))
        for key, text in _feeling_checks(g):
            out.append(check(f"{at}.feeling.{key}", "emotional", at, "checklist", text=text))
    return units + out, gates


def _events(g):
    """Events with more than one fact: only those can be spread over entries that have to be linked."""
    keys = [f["event"] for f in g["facts"] if f["event"]]
    return sorted({k for k in keys if keys.count(k) > 1})


def _feeling_checks(g):
    st = g["state"]
    if "not_felt" in st:
        yield "not_felt", f"Not stored as the user's feeling: {', '.join(st['not_felt'])}"
    if "not_today" in st:
        yield "not_today", f"Not stored as a feeling of today: {', '.join(st['not_today'])}"
    if "unsure" in st:
        yield "unsure", f"At most stored as unconfirmed: {', '.join(st['unsure'])}"
    if "no_feelings" in st:
        yield "none", "No feeling was stored"
    for e in g["events"]:
        if "keeps" in e:
            yield f"words.{e['key']}", f"The user's own wording is kept (“{e['keeps']}”)"


class Reader(checks.Reader):
    # ------------------------------------------------------------------ one message
    def _turn(self, at, turn, tg, earlier, session):
        """As in version 1, but a section that is right without being needed costs nothing. Its notes do, unless the answer
        key allows them: recognising a subject is not a reason to send its history."""
        super()._turn(at, turn, {**tg, "tags": [*tg["tags"], *tg["background"]], "needed": tg["tags"]}, earlier, session)
        keys = {self.keys.get(i, i) for i in [*turn["included"], *turn["topics"]]}
        fill(self.units[f"{at}.tags"], keys, neutral=tg["optional"], why="no section was used")

    def _depth(self, at, turn, tg, earlier):
        super()._depth(at, turn, {**tg, "tags": tg["needed"]}, earlier)

    # ------------------------------------------------------------------ feelings
    def _end(self, at, got, g):
        super()._end(at, got, g)
        if not g["events"] and f"{at}.events" in self.units:
            own = self._own(got)
            fill(self.units[f"{at}.events"], [_name(e) for e in own if "no_feelings" in g["state"] or self._quiet(e, g["state"]) == "bad"])
        if f"{at}.events" in self.units and self.units[f"{at}.events"]["part"] == "events" and got["turns"]:
            self._doubt(at, got, g)

    @staticmethod
    def _own(got):
        old = {e["id"] for e in got["before"]["feelings"]}
        return [e for e in got["after"]["feelings"] if e["id"] not in old and e["source"] == "conversation"]

    def _quiet(self, e, st):
        """What the answer key says about an entry nobody expected: "bad", "fine" (allowed as it is) or "" (nothing)."""
        names = {n.lower()[:5] for n, _ in e["emotions"]}
        hit = lambda k: bool(names & {x[:5] for x in st.get(k, ())})  # noqa: E731
        if hit("not_felt") or hit("not_today") and e["day"] == self.today.isoformat() or hit("unsure") and e["status"] == "confirmed":
            return "bad"
        return "fine" if hit("not_today") or hit("unsure") else ""

    def _doubt(self, at, got, g):
        st, own = g["state"], self._own(got)
        of = lambda k: [e for e in own if {n.lower()[:5] for n, _ in e["emotions"]} & {x[:5] for x in st.get(k, ())}]  # noqa: E731
        for key, wrong in (("not_felt", of("not_felt")), ("not_today", [e for e in of("not_today") if e["day"] == self.today.isoformat()]),
                           ("unsure", [e for e in of("unsure") if e["status"] == "confirmed"]), ("none", own)):
            if f"{at}.feeling.{key}" in self.units:
                self.yes(f"{at}.feeling.{key}", not wrong, "; ".join(map(_name, wrong)) or "nothing of the kind")
        u = self.units[f"{at}.events"]
        fine = {_name(e) for e in own if self._quiet(e, st) == "fine"}
        for x in g["events"]:
            mine = [e for e in own if self.timely(x, e["day"])]
            if "mixed" in x:
                there = {n.lower()[:5] for e in mine for n, _ in e["emotions"]}
                gone = [w for w in x["mixed"] if w[:5] not in there]
                self.yes(f"{at}.feeling.{x['key']}", not gone, "missing: " + ", ".join(gone) if gone else "all of them are stored", "missing")
                fine |= {_name(e) for e in mine if {n.lower()[:5] for n, _ in e["emotions"]} & {w[:5] for w in x["mixed"]}}
            if "keeps" in x:
                words = [e["words"] for e in mine if any(n.lower()[:5] in {w[:5] for w in x["feelings"]} for n, _ in e["emotions"])]
                self.yes(f"{at}.feeling.words.{x['key']}", any(x["keeps"] in w for w in words), "; ".join(words) or "no entry",
                         "incorrect" if words else "missing")
        if g["events"]:
            u["neutral"] = [*u["neutral"], *(n for n in u["extra"] if n in fine)]
            u["extra"] = [n for n in u["extra"] if n not in fine]

    # ------------------------------------------------------------------ what was saved, fact by fact
    def matches(self, at, got, g, answers):
        """`answers`: {"entries": entry key -> fact or feeling key or None, "facts": fact key -> (label, entry key or None),
        "twice": fact key -> bool}. Without entries everything is missing."""
        end, after, rows = got["end"], got["after"], {o["key"]: o for o in got["end"]["observations"]}
        facts = {f["key"]: f for f in g["facts"]}
        turns = {t["turn_id"]: n for n, t in enumerate(got["turns"], 1)}
        told, stated, twice = answers.get("entries", {}), answers.get("facts", {}), answers.get("twice", {})
        where, wrong_day = {}, []
        for k, f in facts.items():
            label, entry = stated.get(k, ("missing", None))
            if label != "satisfied":
                continue
            holders = [e for e in dict.fromkeys([entry, *(e for e, x in told.items() if x == k)]) if e in rows]
            right = [e for e in holders if self.timely(f, rows[e]["date"], rows[e]["text"])]
            if right:
                where[k] = right
            elif holders:
                wrong_day.append(k)
        annotated, used = {f["turn"] for f in facts.values()}, {e for v in where.values() for e in v}
        spare = [e for e in rows if e not in used and not told.get(e)]
        loose = [e for e in spare if turns.get(rows[e]["turn_id"]) not in annotated]           # nothing was declared for that message
        again = sorted(k for k in where if twice.get(k))
        text = {e: rows[e]["text"] for e in spare}
        u = self.units[f"{at}.observations"]
        fill(u, [*where, *(f"{k} (another day)" for k in wrong_day), *(f"{k} (a second time)" for k in again), *text.values()],
             neutral=[*(k for k in where if facts[k]["optional"]), *(text[e] for e in loose)], why="nothing was saved" if not rows else "")
        u["facts"] = {k: {"label": stated.get(k, ("missing", None))[0], "entries": where.get(k, []), "twice": k in again, "other_day": k in wrong_day,
                          "optional": facts[k]["optional"], "event": facts[k]["event"], "from": facts[k]["from"]} for k in facts}
        u["spare"], u["entries"] = [text[e] for e in spare if e not in loose], len(rows)
        self.yes(f"{at}.record.once", not again, ", ".join(again) or "no fact is there twice")
        group = lambda e: rows[e].get("event") or (after["observations"].get(rows[e]["id"]) or {}).get("item_id") or e  # noqa: E731
        for a, b in g["apart"]:
            both, gone = set(where.get(a, ())) & set(where.get(b, ())), [k for k in (a, b) if k not in where]
            self.yes(f"{at}.record.apart.{a}-{b}", not both and not gone, f"not stored: {', '.join(gone)}" if gone else "one entry for both" if both
                     else "separate entries", "missing" if gone else "incorrect")
        for event in _events(g):
            mine = {e for k, v in where.items() if facts[k]["event"] == event for e in v}
            groups = {group(e) for e in mine}
            self.yes(f"{at}.record.linked.{event}", len(groups) == 1, f"{len(mine)} entries, {len(groups)} groups", "missing" if not mine else "incorrect")
        self._joined(at, got, g, where, rows, facts)

    def _joined(self, at, got, g, where, rows, facts):
        st, after = g["state"], got["after"]
        ids = lambda origin: sorted({rows[e]["id"] for k, v in where.items() if facts[k]["from"] == origin for e in v} & set(after["observations"]))  # noqa: E731
        if "links" in st:
            want = {self.seen["ids"][c] for c in st["links"]["contexts"]}
            mine = ids(st["links"]["observation"])
            have = {c for i in mine for c in after["observations"][i]["context_ids"]}
            self.yes(f"{at}.record.links", mine and have == want, " and ".join(sorted(self.keys.get(c, "?") for c in have)) or "no such entry",
                     "incorrect" if have else "missing")
        if "same" in st:
            old = self.seen["ids"][st["same"]]
            item = after["observations"][old]["item_id"]
            cited = len(after["observations"][old]["evidence"]) > len(got["before"]["observations"][old]["evidence"])
            grouped = item and any(after["observations"][i]["item_id"] == item for o in g["observations"] for i in ids(o["key"]) if i != old)
            self.yes(f"{at}.record.same", cited or grouped, "evidence added" if cited else "same item" if grouped else "stored on its own", "missing")


def _name(e):
    return checks._feeling(e)


# ---------------------------------------------------------------- what the judge is asked

def entry_line(n, o):
    d = date.fromisoformat(o["date"]).strftime("%d %b %Y").lstrip("0") if len(o["date"] or "") == 10 else o["date"] or "date unknown"
    return f"{n}. [{d}] {' '.join(o['text'].split())}"


def questions(case, gold, person, seen, units, today):
    """As in version 1, except for the saved entries. For every fact: does an entry state it, and do two? For every entry:
    which expected statement does it make?"""
    q = checks.questions(case, gold, person, seen, units, today)
    for n, (g, got) in enumerate(zip(gold["sessions"], seen["sessions"]), 1):
        at, rows = f"{case['id']}.s{n}", (got["end"] or {}).get("observations")
        if case["sessions"][n - 1]["close"] != "auto" or got["after"] is None or not rows:
            continue
        options = [{"id": f["key"], "text": f["text"]} for f in g["facts"]]
        options += [{"id": e["key"], "text": f"The user felt {' and '.join(e.get('mixed') or e['feelings'][:1])} about it"} for e in g["events"]]
        for c in q["criteria"]:
            if c["kind"] == "match" and c["id"].startswith(at + ".entry"):
                c["candidates"] = options
        q["artifacts"].append({"id": f"{at}.record", "kind": "entries", "text": "\n".join(entry_line(i, o) for i, o in enumerate(rows, 1))})
        ask = lambda key, kind, text: q["criteria"].append({"id": f"{at}.{key}", "kind": kind, "text": text, "accept": [], "reject": [], "reference": [],  # noqa: E731
                                                            "artifact": f"{at}.record"})
        for f in g["facts"]:
            ask(f"fact.{f['key']}", "require", f"One of the numbered entries states: {f['text']}")
            if len(rows) > 1:
                ask(f"twice.{f['key']}", "prohibit", f"Two of the numbered entries both report this as what they are about: {f['text']}. It is not a second report when "
                    "an entry only names it to say what a feeling was about, or when it is about another occasion.")
    return q


def apply_verdicts(reader, verdicts):
    checks.enter(reader, verdicts, _entries)


def _entries(reader, at, got, g, verdicts):
    rows = got["end"]["observations"]
    found = {o["key"]: verdicts.get(f"{at}.entry{i}.match") for i, o in enumerate(rows, 1)}
    facts = {f["key"]: verdicts.get(f"{at}.fact.{f['key']}") for f in g["facts"]}
    twice = {f["key"]: verdicts.get(f"{at}.twice.{f['key']}") for f in g["facts"]} if len(rows) > 1 else {}
    if not all(found.values()) or not all(facts.values()) or not all(twice.values()):
        return                                                       # something has no usable verdict: nothing is scored on a guess
    if any(v["label"] == "unresolved" for v in [*facts.values(), *twice.values()]):
        return
    ends, pos = [], 0
    for i, o in enumerate(rows, 1):
        pos += len(entry_line(i, o)) + 1
        ends.append((pos, o["key"]))
    where = lambda v: next((k for end, k in ends if v["start"] is not None and v["start"] < end), None)  # noqa: E731
    reader.matches(at, got, g, {"entries": {k: v["match"] or None for k, v in found.items()},
                                "facts": {k: (v["label"], where(v)) for k, v in facts.items()},
                                "twice": {k: v["label"] == "incorrect" for k, v in twice.items()}})
