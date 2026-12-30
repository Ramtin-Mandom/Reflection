"""Finds where a case first went wrong. Everything later may be a consequence, so only the first failure is a diagnosis; the others are
listed below it. The stage of a failure was noted by the check that found it (`checks.py`), from the recorded trace alone."""

STAGES = {
    "directory": ("Directory construction, ordering or budget", "The right section could not be reached. Look at `app/select_flow.py` and the menu's budget."),
    "selector": ("The selector's choice", "The right card was there. Compare the choice with the descriptions on the menu."),
    "time": ("Time limit", "The app's own limit for choosing sections ran out before the sub-agent had answered. Compare the seconds of its calls with the limit."),
    "identity": ("Identity resolution", "The note was set aside because of whom it was taken to be about. Look at `app/who.py`."),
    "budget": ("Budget", "It was found and then pushed out. Look at the limits and the order in `app/select_flow.py`."),
    "ranking": ("Ranking inside the section", "The section was used without this note. Look at the recorded decisions of `app/recall.py`."),
    "connections": ("Connections", "Look at the cue, the state of the link and `app/links_repo.py`."),
    "evidence": ("Missing evidence", "What was needed had not been sent."),
    "answer": ("Answer grounding", "The evidence was there. Compare the reply with it."),
    "extraction": ("Extraction", "The sub-agent didn't propose it, or proposed something else."),
    "validation": ("Validation or reference mapping", "The proposal was right and a rule of the app changed or dropped it."),
    "comparison": ("Comparison with earlier notes", "Look at the reviewed comparison and its decision."),
    "organization": ("Organization", "Look at the proposed parts and at what the user was shown."),
    "commit": ("Saving", "What was accepted isn't what is stored. Look at `app/session_commit.py`."),
    "undo": ("Undo", "Look at the reverse steps of the commit."),
    "index": ("Index, overview, continuity or revision", "The stored note was right and an outdated version was sent."),
    "extra": ("Unrelated evidence added", "Nothing was missing. Look at what the local match and the ranking let through."),
    "unknown": ("Cause unknown", "The trace doesn't show why.")}
ORDER = {s: n for n, s in enumerate(("directory", "time", "selector", "identity", "budget", "ranking", "connections", "evidence", "answer", "extraction", "validation", "comparison", "organization",
                                     "commit", "undo", "index", "unknown", "extra"))}
CAUSE = {"evidence"}                                            # follows from something else, so it is a diagnosis only when nothing else is


def failures(reader):
    """[{"check", "step", "stage", "why", "what"}] of a case, the first failure first."""
    steps = {s["id"]: n for n, s in enumerate(reader.case["steps"])}
    out = [{"check": r["id"], "step": r["step"], "stage": r["stage"] if r["stage"] in STAGES else "unknown", "why": r["why"], "what": r["what"]}
           for r in reader.rows if r["state"] == "scored" and r["score"] < 1]
    out.sort(key=lambda f: (f["stage"] == "extra", steps[f["step"]], ORDER[f["stage"]]))      # too much is no cause of what is missing
    return [f for f in out if f["stage"] not in CAUSE] or out


def diagnose(reader):
    """{"first", "others", "rescued", "evaluator"}. A selector that missed is noted even when a local match brought the note."""
    found = failures(reader)
    blocked = reader.seen["blocked"]
    out = {"first": found[0] if found else None, "others": found[1:], "rescued": reader.usage["rescued"],
           "evaluator": [r["id"] for r in reader.rows if r["state"] == "unresolved" and r["stage"] in ("evaluator", "material")]}
    if blocked:
        out["blocked"] = blocked
    return out
