"""What became of every observation and feeling the sub-agent returned at End session, one by one.

Diagnosis only: nothing here earns or costs a point. It reads the recorded request and the raw answer, checks each returned part
alone with the app's own checks, and looks up whether a stored entry quotes the same words. So a fact that was found and then
dropped is never reported as one that was not found.

A recording of an app from before version 2.1 has no reasons of its own. That app followed labels only; a part that names its
section instead, passes every other check and was not stored was therefore lost by that rule.
"""
import json
from collections import Counter

from app import references, validation as v
from app import session_extract as ex

KEY = {"observations": "observations", "feelings": "reports"}
# How a returned part ended.
SAVED, PARTLY, REFERENCE, VALIDATION, INTENDED, NOT_WRITTEN, REFUSED = (
    "saved", "saved in part of its sections", "lost: its section could not be followed", "lost: another check failed", "left out on purpose",
    "lost: passed the checks and was not written", "lost: the job was given up")
STAGE = {SAVED: "committed", PARTLY: "references", REFERENCE: "references", VALIDATION: "validation", INTENDED: "validation", NOT_WRITTEN: "commit",
         REFUSED: "validation"}
# Reasons that lie in what the model returned. The others are the app's: a rule, a limit, a deleted section, a failed write.
BY_MODEL = (*v.FORMAT, *v.SOURCES, *v.SECTIONS, v.PARTIAL_SECTIONS, v.UNKNOWN_DAY)


def frozen_of(prompt, others=()):
    """The conversation and sections of a recorded request, as the app's checks need them. A section's ID is its label."""
    data = json.loads(prompt)
    rows = [{"label": m["id"], "id": m["id"], "seq": n, "role": "assistant" if m.get("speaker") == "assistant" else "user", "text": m["text"],
             "day": m["date"], "time": m["time"], "weekday": m["weekday"]} for n, m in enumerate(data["messages"], 1)]
    return ex.Frozen(rows, 0, {k: {"type": "context", "id": k, "name": name} for k, name in data.get("sections", {}).items()}, [], [],
                     data.get("now", {}), frozenset(map(references.plain, others)))


def last_call(seen, got, purpose):
    """The last recorded call of this End session for a purpose, or None."""
    ids = set((got["end"] or {}).get("calls") or ())
    return next((c for c in reversed(seen["calls"]) if c["id"] in ids and c["purpose"] == purpose), None)


def session(seen, n, purpose="observations", others=()):
    """{"requested", "responded", "readable", "code", "items"} for the end of session `n` (from 1), or None when it was not ended with
    the sub-agent. Each item: {"quote", "text", "sections", "turn" (number of its message), "canonical", "normalized", "outcome", "reason",
    "ids" (stored entries that quote it)}."""
    got = seen["sessions"][n - 1]
    end = got["end"]
    if not end or "jobs" not in end:
        return None
    call = last_call(seen, got, purpose)
    out = {"requested": purpose in end["jobs"], "responded": bool(call and call["outcome"] == "answered"), "readable": False,
           "code": (call or {}).get("code", ""), "items": []}
    data = call["output"] if out["responded"] else None
    rows = data.get(KEY[purpose]) if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return out
    out["readable"] = True
    frozen = frozen_of(call["prompt"], others)
    numbers = {t["turn_id"]: i for i, t in enumerate(got["turns"], 1)}
    by_text = {t["message"].strip(): i for i, t in enumerate(got["turns"], 1)}
    old_app = "checks" not in ((end.get("record") or {}))
    given_up = (end.get("failed") or {}).get(purpose)
    for item in rows:
        out["items"].append(_item(item, purpose, frozen, got, numbers, by_text, old_app, given_up))
    return out


def _item(item, purpose, frozen, got, numbers, by_text, old_app, given_up):
    parse = ex.parse_observations if purpose == "observations" else ex.parse_feelings
    found, checks = parse({KEY[purpose]: [item]}, frozen)
    item = item if isinstance(item, dict) else {}
    named = item.get("sections") if isinstance(item.get("sections"), list) else []
    turn = frozen.turn(item.get("source"))
    row = {"quote": str(item.get("quote") or ""), "text": str(item.get("text") or ", ".join(map(str, item.get("feelings") or ()))),
           "sections": [str(x) for x in named], "turn": by_text.get(turn["text"].strip()) if turn else None,
           "canonical": all(x in frozen.labels for x in named), "normalized": checks.normalized_references, "ids": []}
    row["ids"] = _stored(row, got, purpose, numbers)
    reason, by_app = next(iter(checks.reasons), ""), False
    if purpose == "observations" and old_app and not reason and not any(references.as_label(x) in frozen.labels for x in named):
        reason, by_app = v.UNKNOWN_SECTION, bool(found)             # that app knew labels only, though the name was clear
    if row["ids"]:
        outcome, reason = (PARTLY, v.PARTIAL_SECTIONS) if checks.partially_resolved else (SAVED, "")
    elif reason in v.EXPECTED:
        outcome = INTENDED
    elif reason:
        outcome = REFERENCE if reason in v.SECTIONS else VALIDATION
    else:
        outcome, reason = (REFUSED, given_up) if given_up else (NOT_WRITTEN, v.PERSISTENCE)
    return {**row, "outcome": outcome, "reason": reason, "by_app": outcome.startswith("lost") and (by_app or reason not in BY_MODEL)}


def _stored(row, got, purpose, numbers):
    """The entries this session added, or gave another source, that quote the same words."""
    if got["after"] is None or row["turn"] is None:
        return []
    message = got["turns"][row["turn"] - 1]["message"]
    span = ex.find_quote(row["quote"], message)
    if span is None:
        return []
    if purpose == "feelings":
        old = {e["id"] for e in got["before"]["feelings"]}
        words = ex.normal(row["quote"])
        return [e["id"] for e in got["after"]["feelings"] if e["id"] not in old and e["source"] == "conversation" and ex.normal(e["words"]) == words]
    return [i for i, o in got["after"]["observations"].items() for e in o["evidence"]
            if numbers.get(e["turn_id"]) == row["turn"] and e["start_pos"] is not None and e["start_pos"] < span[1] and span[0] < e["end_pos"]]


# ---------------------------------------------------------------- the way of one fact

SAVING = ("stated", "requested", "responded", "in the answer", "schema", "references", "validated", "committed")
LOST = {"requested": "extraction_not_requested", "responded": "infrastructure_error", "in the answer": "extraction_missing", "schema": "schema_invalid",
        "references": "reference_resolution_failed", "validated": "validation_rejected", "committed": "persistence_failed"}


def fate(reader, seen, n, key):
    """How far something that was told in session `n` got: {"stages": {name: True, False or None}, "lost": the first stage that failed,
    "class", "why"}. `key`: of an observation or, as "f1", of a feeling. A stage after the first failure was never reached and is None."""
    g = reader.gold["sessions"][n - 1]
    feeling = next((e for e in g["events"] if e["key"] == key), None)
    told = feeling or next(o for o in g["observations"] if o["key"] == key)
    info = session(seen, n, "feelings" if feeling else "observations", hidden_names(reader))
    st, why = dict.fromkeys(SAVING), ""
    st["stated"] = True
    if info is None:
        return {"stages": st, "lost": "", "class": "", "why": "the session was closed without the sub-agent"}
    message = reader.case["sessions"][n - 1]["turns"][told["turn"] - 1]
    at = message.find(told["quote"])
    mine = [i for i in info["items"] if i["turn"] == told["turn"] and (s := ex.find_quote(i["quote"], message)) and s[0] < at + len(told["quote"]) and at < s[1]]
    st["requested"] = info["requested"]
    if info["requested"]:
        st["responded"] = info["responded"] or info["code"] == "malformed"
        why = f"the call ended with {info['code'] or 'no answer'}" if not info["responded"] else ""
    if st["responded"]:
        st["schema"] = info["readable"]
        why = why or ("" if info["readable"] else "the answer didn't have the expected parts")
    if st["schema"]:
        st["in the answer"] = bool(mine)
        why = "" if mine else f"none of the {len(info['items'])} returned parts quotes these words"
    if st["in the answer"]:
        kept = [i for i in mine if i["outcome"] in (SAVED, PARTLY)]
        best = kept or [i for i in mine if i["outcome"] in (NOT_WRITTEN, REFUSED)] or [i for i in mine if i["outcome"] in (VALIDATION, INTENDED)] or mine
        st["references"] = best[0]["outcome"] != REFERENCE
        if st["references"]:
            st["validated"] = best[0]["outcome"] not in (VALIDATION, INTENDED)
        if st["validated"]:
            st["committed"] = bool(kept)
        why = "" if kept else f"the sub-agent returned it ({len(mine)}×) and it was dropped: {best[0]['reason']}" + (
            f", sections given as {', '.join(best[0]['sections']) or 'none'}" if best[0]["outcome"] == REFERENCE else "")
    lost = next((s for s in ("requested", "responded", "schema", "in the answer", "references", "validated", "committed") if st[s] is False), "")
    cls = LOST.get(lost, "")
    if lost == "schema" and info["code"] == "malformed":
        cls = "provider_output_malformed"
    return {"stages": st, "lost": lost, "class": cls, "why": why}


def hidden_names(reader):
    return [c["name"] for c in reader.person["contexts"] if c["key"] not in reader.case["contexts"]]


# ---------------------------------------------------------------- figures of a case and of the run

def case(reader, seen):
    """[{"at", "purpose", "requested", "responded", "readable", "due" (is something expected?), "items"}] of every ended session."""
    out = []
    for n, g in enumerate(reader.gold["sessions"][:len(seen["sessions"])], 1):
        for purpose in KEY:
            info = session(seen, n, purpose, hidden_names(reader))
            if info is None or purpose == "feelings" and not info["requested"]:
                continue
            due = bool(g["events"]) if purpose == "feelings" else any(not f["optional"] for f in g["facts"])
            out.append({"at": f"{reader.case['id']}.s{n}", "purpose": purpose, "due": due, **info})
    return out


def answer_kind(x):
    """What an answer was as a whole."""
    if not x["requested"]:
        return "not asked"
    if not x["responded"] or not x["readable"]:
        return "no valid answer"
    if not x["items"]:
        return "empty and valid, although something was expected" if x["due"] else "empty and valid, nothing was expected"
    lost = [i for i in x["items"] if i["outcome"].startswith("lost")]
    if any(i["outcome"] == NOT_WRITTEN for i in lost):
        return "a write failed"
    kept = [i for i in x["items"] if i["outcome"] in (SAVED, PARTLY)]
    return "useful, everything kept" if not lost else "useful, partly rejected" if kept else "useful, all of it rejected"


def summary(cases, purpose="observations"):
    """The figures of the report as [right, of] or counts. `cases`: rows of a result that have "integrity"."""
    rows = [x for c in cases for x in c.get("integrity") or () if x["purpose"] == purpose]
    items = [i for x in rows for i in x["items"]]
    n = lambda *outcomes: sum(i["outcome"] in outcomes for i in items)  # noqa: E731
    meant = [i for i in items if i["outcome"] != INTENDED]
    ended = [x for x in rows if x["requested"]]
    failed = [x for x in ended if x["due"] and not any(i["outcome"] in (SAVED, PARTLY) for i in x["items"])]
    named = [i for i in items if not i["canonical"] and any(references.as_label(s) != s for s in i["sections"])]
    return {"returned": len(items), "canonical": [sum(i["canonical"] for i in items), len(items)],
            "normalized": sum(i["normalized"] > 0 and i["outcome"] in (SAVED, PARTLY) for i in items),
            "by_name": sum(i["outcome"] in (SAVED, PARTLY) for i in named), "partial": n(PARTLY), "rejected": len(items) - n(SAVED, PARTLY),
            "reasons": dict(sorted(Counter(i["reason"] for i in items if i["reason"]).items())),
            "by_model": sum(i["outcome"].startswith("lost") and not i["by_app"] for i in items),
            "by_app": sum(i["by_app"] for i in items),
            "private": sum(i["reason"] == v.SENSITIVE for i in items), "duplicates": sum(i["reason"] == v.DUPLICATE for i in items),
            "lost": n(REFERENCE, VALIDATION, NOT_WRITTEN, REFUSED), "persisted": [n(SAVED, PARTLY), len(meant)],
            "failed_sessions": [len(failed), sum(x["due"] for x in ended)],
            "answers": dict(sorted(Counter(answer_kind(x) for x in rows).items()))}


def losses(cases):
    """Every part that was lost, with the synthetic words that show it: [(place, purpose, item)]."""
    return [(x["at"], x["purpose"], i) for c in cases for x in c.get("integrity") or () for i in x["items"] if i["outcome"].startswith("lost") or i["outcome"] == PARTLY]
