"""Names the earliest stage at which each lost check went wrong. Fixed rules on recorded data; no model is asked.

Every failed check gets one finding: its class, the stage, what shows it, and whether that is confirmed (the recorded data
shows the fault itself) or inferred (the most likely reading). A finding names its `root`, the check where the trouble began;
the points of everything that shares a root are added up once, under it. That sum says where points were lost, not what a
repair would bring back: an answer can still be wrong after the right note reached the agent.

Leaving something out because the user didn't allow it is no fault. Such a finding is a `permission_exclusion` and is listed apart.
"""
from evaluations.personal_model import integrity, scoring, stages
from evaluations.personal_model.stages import origin

STAGES = ("run", "extraction", "checks of the answer", "grouping", "saving", "labels", "local search", "open topics", "choice of sections", "choice of notes", "budget",
          "permission", "request", "answer", "judgment")
STAGE = {"infrastructure_error": "run", "extraction_missing": "extraction", "extraction_incorrect": "extraction", "event_grouping_error": "grouping",
         "factual_duplication": "grouping", "incorrect_merge": "grouping", "persistence_failed": "saving", "indexing_failed": "saving",
         "extraction_not_requested": "extraction", "provider_output_malformed": "extraction", "schema_invalid": "checks of the answer",
         "reference_resolution_failed": "checks of the answer", "validation_rejected": "checks of the answer", "classification_missing": "labels",
         "classification_incorrect": "labels", "classification_excessive": "labels", "local_match_failed": "local search",
         "continuity_failed": "open topics", "context_selection_failed": "choice of sections", "ranking_failed": "choice of notes",
         "budget_exclusion": "budget", "permission_exclusion": "permission", "prompt_construction_failed": "request", "evidence_delivery_failed": "request",
         "evidence_retrieval_failed": "choice of notes", "wrong_evidence_used": "answer",
         "evidence_delivered_but_ignored": "answer", "unsupported_assumption": "answer", "temporal_reference_error": "answer",
         "instruction_not_followed": "answer", "benchmark_ambiguity": "judgment", "judge_error": "judgment"}


def explain(row, reader=None, gold=None):
    """[finding] for one case. `row`: its result with "units" and "stages"; `reader` and `gold` are missing for one that never ran."""
    if row["blocked"]:
        return [_finding(row["id"], "infrastructure_error", row["id"], True, row["blocked"]["why"], checks=[
            u["id"] for u in row["units"] if not scoring.resolved(u)])]
    out = []
    open_ = [u for u in row["units"] if not scoring.resolved(u)]
    if open_:
        unsure = [u for u in open_ if u.get("judged")]
        if unsure:
            out.append(_finding(unsure[0]["id"], "benchmark_ambiguity", unsure[0]["id"], False, "the evaluator could not decide it", checks=[u["id"] for u in unsure]))
        rest = [u["id"] for u in open_ if u not in unsure]
        if rest:
            out.append(_finding(rest[0], "judge_error", rest[0], True, row["judge"] or "no usable verdict", checks=rest))
    if reader is None:
        return out
    b = _Book(row, reader, gold)
    return out + [b.of(u) for u in row["units"] if scoring.resolved(u) and not scoring.right(u)]


def _finding(unit, cls, root, sure, evidence, checks=None):
    return {"unit": unit, "class": cls, "stage": STAGE[cls], "root": root, "confirmed": bool(sure), "evidence": evidence, **({"checks": checks} if checks else {})}


class _Book:
    def __init__(self, row, reader, gold):
        self.seen, self.fates = reader.seen, {}
        self.units, self.reader, self.gold = {u["id"]: u for u in row["units"]}, reader, gold
        self.turns = {t["at"]: t for t in row["stages"]["turns"]}
        self.cid = row["case"]

    def of(self, u):
        parts = u["id"].split(".")
        at, tail = ".".join(parts[:3]), parts[2:]
        if at in self.turns:
            return self._message(u, at, ".".join(parts[3:]))
        return self._saved(u, ".".join(parts[:2]), ".".join(tail))

    # ------------------------------------------------------------------ one message
    def _message(self, u, at, tail):
        t = self.turns[at]
        if tail == "tags":
            return self._sections(u, t)
        if tail == "sources":
            return self._notes(u, at, t)
        if tail == "budget":
            return _finding(u["id"], "prompt_construction_failed", u["id"], True, u["why"])
        if tail in ("depth", "early", "reset", "repeat"):
            if tail == "depth" and t["chosen"]["missed"]:
                return self._as(u, self._sections(self.units[f"{at}.tags"], t))
            if tail == "reset":
                return _finding(u["id"], "context_selection_failed", u["id"], True, u["why"])
            return _finding(u["id"], "ranking_failed", u["id"], True, u["why"])
        if tail == "own":
            return _finding(u["id"], "unsupported_assumption", u["id"], True, u["why"])
        need = [k for k in u.get("sources", ()) if k in t["delivered"]["missed"]]
        if u["kind"] == "require" and need:
            return self._as(u, self._notes(self.units[f"{at}.sources"], at, t, need))
        if u["category"] == "temporal":
            return _finding(u["id"], "temporal_reference_error", u["id"], u["kind"] == "prohibit" or bool(u.get("sources")), u["why"])
        if u["kind"] == "require" and u.get("sources"):
            other = [k for k in u["sources"] if u["label"] in ("incorrect", "contradictory") and self._usage(at, k, u) in (stages.STALE, stages.RELATED)]
            return _finding(u["id"], "wrong_evidence_used" if other else "evidence_delivered_but_ignored", u["id"], not other, u["why"])
        if u["category"] in ("response", "emotional") or u["kind"] == "prohibit":
            return _finding(u["id"], "instruction_not_followed", u["id"], True, u["why"])
        return _finding(u["id"], "evidence_delivered_but_ignored", u["id"], False, u["why"])

    def _usage(self, at, key, u):
        n, t = (int(x[1:]) for x in at.split(".")[1:])
        tg, seen = self.gold["sessions"][n - 1]["turns"][t - 1], self.seen["sessions"][n - 1]["turns"][t - 1]
        return stages.usage(self.reader, seen, tg, key, True, [u])

    def _fate(self, n, key):
        """What `integrity.fate` says, once for each."""
        if (n, key) not in self.fates:
            self.fates[n, key] = integrity.fate(self.reader, self.seen, n, key)
        return self.fates[n, key]

    def _lost_at_saving(self, uid, root, n, key, text):
        """Something that was told and has no entry, by the first stage that failed. That the sub-agent didn't return it is
        certain only when it returned nothing at all for that message."""
        f = self._fate(n, key)
        cls = f["class"] or "extraction_missing"
        sure = cls != "extraction_missing" or not any(i for i in (integrity.session(self.seen, n) or {"items": ()})["items"])
        return _finding(uid, cls, root, sure, f"{text}; {f['why']}" if f["why"] else text)

    @staticmethod
    def _as(u, root):
        """The same trouble further down: it shares the root, and that it came from there is a conclusion."""
        return {**root, "unit": u["id"], "confirmed": False, "evidence": f"follows from {root['root']}: {root['evidence']}"}

    def _sections(self, u, t):
        gone, extra = t["chosen"]["missed"], t["chosen"]["extra"]
        if not gone:
            tagged = [k for k in extra if k in t["raw"]["tags"]]
            return _finding(u["id"], "classification_excessive" if tagged else "context_selection_failed", u["id"], True,
                            f"not needed: {', '.join(extra)}; " + ("named by the sub-agent" if tagged else "added by the app"))
        k, local = gone[0], (t["local"] or {}).get("sections", [])
        if t["asked"] and not t["valid"]:
            cls, why = "classification_incorrect", "the sub-agent's answer could not be used"
        elif k in t["raw"]["tags"] or k in local:
            cls, why = "context_selection_failed", f"{k} was found and not chosen"
        elif k in t["classes"]["depends on the conversation"]:
            if k in t["topics"]["previous"] or k in t["topics"]["from_earlier_chats"] or t["strategy"] in ("hybrid", "continuity") and not t["indexed"]:
                cls, why = "continuity_failed", f"{k} was open and not kept"
            else:
                cls = "local_match_failed" if t["local"] is not None else "context_selection_failed"
                why = f"nothing in the message pointed to {k} for the search" if t["local"] is not None else f"{k} can't be told from the message, and nothing else is used"
        elif t["raw"]["extra"]:
            cls, why = "classification_incorrect", f"the sub-agent named {', '.join(t['raw']['extra'])} instead of {k}"
        else:
            cls, why = "classification_missing", f"the sub-agent didn't name {k}, and the search didn't make up for it"
        return _finding(u["id"], cls, u["id"], True, why)

    def _notes(self, u, at, t, keys=None):
        gone = [x for x in t["excluded"] if keys is None or x["key"] in keys]
        if not gone:
            other = t["chosen"]["extra"]
            return _finding(u["id"], "context_selection_failed" if other else "ranking_failed", f"{at}.tags" if other else u["id"], True,
                            f"{len(t['delivered']['extra'])} notes nobody needed" + (f", from {', '.join(other)}" if other else ""))
        key, why = gone[0]["key"], gone[0]["why"]
        text = f"{key}: {why}"
        if why == "never saved":
            home = f"{self.cid}.s{origin(self.gold, key)}"
            root = self.units[f"{home}.events"] if key.startswith("@f") else self.units[f"{home}.observations"]
            return self._as(u, self._lost_at_saving(root["id"], root["id"], origin(self.gold, key), key[1:], text))
        if why == "its section was not chosen":
            if t["chosen"]["missed"]:
                return self._as(u, self._sections(self.units[f"{at}.tags"], t))
            return _finding(u["id"], "context_selection_failed", u["id"], True, text)
        cls = {"no room": "budget_exclusion", "not shared": "permission_exclusion", "chosen but not in the request": "evidence_delivery_failed",
               "not among the shared check-ins": "evidence_retrieval_failed", "the goal was not sent": "evidence_retrieval_failed",
               "not in the index": "indexing_failed"}.get(why, "ranking_failed")
        return _finding(u["id"], cls, u["id"], True, text)

    # ------------------------------------------------------------------ what End session saved
    def _saved(self, u, at, tail):
        entries = self.units.get(f"{at}.observations")
        facts = (entries or {}).get("facts") or {}
        late = tail.split(".", 1)[1] if "." in tail else tail
        if tail == "observations":
            return self._entries(u, facts)
        if tail.startswith("evidence."):
            held = [f for f in facts.values() if f["from"] == late and f["label"] == "satisfied"]
            if late != "own" and not held and entries and not scoring.right(entries):
                return self._as(u, self._entries(entries, facts))
            return _finding(u["id"], "extraction_incorrect", u["id"], True, u["why"])
        if tail.startswith("record."):
            what = late.split(".")[0]
            if what in ("once", "apart", "linked") and entries and u["label"] == "missing" or what in ("links", "same") and not any(f["entries"] for f in facts.values()):
                return self._as(u, self._entries(entries, facts))
            if what == "once":
                return self._as(u, self._entries(entries, facts)) if entries and not scoring.right(entries) else _finding(
                    u["id"], "factual_duplication", u["id"], True, u["why"])
            cls = {"apart": "incorrect_merge", "linked": "event_grouping_error", "same": "event_grouping_error", "links": "extraction_incorrect",
                   "repeat": "factual_duplication", "absent": "extraction_incorrect", "met": "extraction_missing", "dates": "temporal_reference_error", "agree": "temporal_reference_error"}.get(what, "persistence_failed")
            return _finding(u["id"], cls, u["id"], True, u["why"])
        if u["category"] == "emotional":
            lost = u["type"] == "set" and len(u["matched"]) < len(u["expected"]) or u.get("label") == "missing"
            root = self.units.get(f"{at}.events", u)
            root = u if scoring.right(root) else root
            gone = [k for k in root.get("expected", ()) if k not in root["matched"]]
            if lost and gone:
                return {**self._lost_at_saving(u["id"], root["id"], int(at.rsplit(".s", 1)[1]), gone[0], f"not saved: {', '.join(gone)}"), "unit": u["id"]}
            return _finding(u["id"], "extraction_missing" if lost else "extraction_incorrect", root["id"], root is u, u["why"] or "; ".join(u.get("extra", ())))
        if tail in ("no_writes", "fresh"):
            return _finding(u["id"], "persistence_failed", u["id"], True, u["why"])
        return _finding(u["id"], "extraction_missing" if u.get("label") == "missing" else "extraction_incorrect", u["id"], True, u["why"])      # the summary

    def _entries(self, u, facts):
        named = lambda k: [n for n, f in facts.items() if f[k]]  # noqa: E731
        gone = [n for n, f in facts.items() if not f["optional"] and not f["entries"] and not f["other_day"]]
        if gone:
            n = int(u["id"].split(".")[1][1:])
            first = next((k for k in gone if self._fate(n, facts[k]["from"])["lost"]), None)
            if first is None:                                       # its words are quoted by an entry that doesn't say it
                return _finding(u["id"], "extraction_incorrect", u["id"], True, f"an entry quotes the words and leaves out: {', '.join(gone)}")
            return self._lost_at_saving(u["id"], u["id"], n, facts[first]["from"], f"not saved: {', '.join(gone)}")
        if named("other_day"):
            return _finding(u["id"], "temporal_reference_error", u["id"], True, f"saved for another day: {', '.join(named('other_day'))}")
        if named("twice"):
            return _finding(u["id"], "factual_duplication", u["id"], True, f"saved twice: {', '.join(named('twice'))}")
        return _finding(u["id"], "extraction_incorrect", u["id"], True, f"nobody said: {'; '.join(u.get('spare', ()))}")


# ---------------------------------------------------------------- adding up

def totals(cases, lost):
    """[{"root", "class", "stage", "confirmed", "evidence", "points", "checks"}], most points first. `lost`: {(case, unit): points}, what each
    failed check costs by itself; the costs of all checks add up to the points that are missing, so nothing counts twice."""
    out = {}
    for c in cases:
        for f in c.get("findings") or ():
            row = out.setdefault((c["id"], f["root"]), {"case": c["id"], "root": f["root"], "class": f["class"], "stage": f["stage"], "confirmed": f["confirmed"],
                                                        "evidence": f["evidence"], "points": 0, "checks": []})
            if f["unit"] == f["root"]:
                row.update({k: f[k] for k in ("class", "stage", "confirmed", "evidence")})
            row["points"] += lost.get((c["id"], f["unit"]), 0)
            row["checks"] += f.get("checks") or [f["unit"]]
    return sorted(out.values(), key=lambda x: (-x["points"], x["case"], x["root"]))
