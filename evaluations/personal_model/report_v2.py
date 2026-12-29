"""The six chapters that only version 2 of the benchmark has. Computed from the result alone, like the rest of the report."""
from evaluations.personal_model import attribution, efficiency, integrity, scoring, severity, stages
from evaluations.personal_model.checks import POLICY
from evaluations.personal_model.scoring import Fraction, show

# Targets for a later live run (docs/deep_testing/personal_model_benchmark_v2.md), in percent.
TARGETS = {"raw": 80, "chosen": 90, "delivered": 90, "continuity": 80, "used": 95}
WHO = {"main": "Main agent", "judge": "Evaluator"}


def percent(value):
    return "–" if value is None else f"{show(value * 100, 1)} %"


def of(pair):
    good, all_ = pair
    return f"{good}/{all_}" + (f" ({percent(Fraction(good, all_))})" if all_ else "")


def chapters(r, f, lost, tools):
    """`tools`: the module `reporting`, for its tables and safe text."""
    cases = tools.headline_cases(r)
    return [_pipeline(cases, tools), _attribution(r, cases, lost, tools), _quality(r, tools), _speed(r, cases, tools), _integrity(cases, tools), _evidence(cases, tools),
            *([_unsupported(cases, tools)] if any("class" in (u.get("evidence") or {}) for c in cases for u in c["units"]) else [])]


def headline(cases):
    """One line for the first page."""
    s = stages.summary(cases)
    if not s["messages"]:
        return ""
    return f"- **Finding the right sections:** {percent(s['chosen']['f1'])} in effect, {percent(s['raw']['f1'])} by the sub-agent's own labels; " \
           f"needed notes delivered {percent(s['delivered']['recall'])}"


# ---------------------------------------------------------------- how information was found

def _pipeline(cases, t):
    s, e = stages.summary(cases), stages.events(cases)
    if not s["messages"]:
        return "## 7. Retrieval pipeline performance\n\nNo message was measured."
    rows = []
    for name, key, note in (("Labels of the sub-agent", "raw", "sections it could tell from the message alone; leaving out the others is fine"),
                            ("The same, as version 1 counted it", "raw_strict", "every section of the answer key"),
                            ("Local search", "local", "sections with a clear match of their own"),
                            ("Open topics", "topics", "messages that depend on what was said before"),
                            ("Sections in effect", "chosen", "**this one is scored**"), ("Notes delivered", "delivered", "against the notes an answer needs")):
        x = s[key]
        goal = TARGETS.get(key)
        rows.append((name, percent(x["precision"]), percent(x["recall"]), percent(x["f1"]), f"{x['exact']}/{x['rows']}", f"{goal} %" if goal else "–", note))
    n, m = s["notes"], s["messages"]
    out = ["## 7. Retrieval pipeline performance", "Each stage is measured by itself. All figures but the sections in effect are diagnosis and earn nothing. Precision, recall "
           "and F1 are taken over all messages together, so they differ a little from the scores on the first page, which are means over people.",
           t.table(("Stage", "Precision", "Recall", "F1", "Exactly right", "Target for F1", "Measured"), rows),
           t.table(("Figure", "Value"), [
               ("Evidence used: checks met of those whose notes were all delivered", of((s["used"]["right"], s["used"]["ready"])) + f", target {TARGETS['used']} %"),
               ("Older notes opened when they should be, and only then", of((s["activation"]["right"], s["activation"]["of"]))),
               ("Notes from an earlier chat that reached the new one", of((s["continuity"]["right"], s["continuity"]["of"])) + f", target {TARGETS['continuity']} %"),
               ("Answers about an earlier chat that were right", of((s["answers"]["right"], s["answers"]["of"]))),
               ("Sections nobody needed", f"{s['unneeded_sections']} in {m} messages"),
               ("Notes sent", f"{n['notes']}, about {n['note_tokens']} tokens"),
               ("Of these not named by the answer key", f"{n['spare_notes']}, about {n['spare_tokens']} tokens; chapter 12 says which were really not needed")])]
    chains = [(c["id"], x) for c in cases for x in c["stages"]["learning"]]
    if chains:
        mark = {True: "yes", False: "**no**", None: "–"}
        short = lambda x: ", ".join(k for k in stages.LEARNING[:-2] if x["stages"][k])  # noqa: E731
        out.append("**From one chat to the next.** Everything a message needs from an earlier chat, along fifteen stages: " + ", ".join(stages.LEARNING) + ". Each chat had a "
                   "new provider conversation. No provider confirms what its model has read, so “received” is never claimed. After the first stage that failed nothing "
                   "later counts as reached: an answer that rests on another note didn't use this one.\n\n"
                   + t.table(("Message", "Needs", "Reached", "First lost at", "Why", "What the answer rests on", "Right"), [
                       (t.link(f"{x['at']}.sources"), t.esc(x["source"]), short(x), x["lost"] or "–", t.esc(x["why"], 200) or "–", x["usage"], mark[x["stages"]["correct"]])
                       for _, x in chains]))
    if e["sessions"]:
        out.append("**What End session saved**, closed sessions: " + f"{e['sessions']}.\n\n" + t.table(("Figure", "Value"), [
            ("Events that are complete (recall)", of(e["events"])), ("Precision of events", of(e["event_precision"])), ("Single facts kept", of(e["facts"])),
            ("Facts stored twice", e["twice"]), ("Facts stored for another day", e["other_day"]), ("Entries nobody asked for", e["made_up"]),
            ("Entries of one event linked", of(e["linked"])), ("Different events kept apart", of(e["apart"])), ("Quotes that lead back to the message", of(e["evidence"])),
            ("Sections of a shared entry", of(e["sections"])), ("Checks of stored feelings", of(e["feelings"]))]))
    return "\n\n".join(out)


# ---------------------------------------------------------------- where it was lost

def _attribution(r, cases, lost, t):
    points = {}
    for value, u, c in lost:
        points[c["id"], u["id"]] = value
    rows = attribution.totals(cases, points)
    out = ["## 8. Failure attribution", "The earliest stage at which each failed check went wrong, by fixed rules from the recorded data. Checks that share a cause are "
           "listed once, with the points of all of them together. The points say where the score was lost. They are not a promise that a repair brings them "
           "back: an answer can still be wrong when the right note has arrived. “Confirmed” means that the recorded data shows the fault itself."]
    if not rows:
        out.append("No check failed.")
    else:
        kinds = {}
        for x in rows:
            k = kinds.setdefault(x["class"], [x["stage"], 0, 0, 0])
            k[1], k[2], k[3] = k[1] + 1, k[2] + len(x["checks"]), k[3] + x["points"]
        out.append(t.table(("Class", "Stage", "Causes", "Checks", "Points"), [(k, v[0], v[1], v[2], show(Fraction(v[3]), 3)) for k, v in sorted(
            kinds.items(), key=lambda kv: (-kv[1][3], kv[0]))]))
        out.append(t.table(("Began at", "Class", "Stage", "Certainty", "What shows it", "Checks", "Points"), [
            (t.link(x["root"]), x["class"], x["stage"], "confirmed" if x["confirmed"] else "inferred", t.esc(x["evidence"], 200), len(x["checks"]), show(Fraction(x["points"]), 3))
            for x in rows]))
        left = [x for x in rows if x["class"] == "permission_exclusion"]
        if left:
            out.append(f"{len(left)} of these were left out because the user hadn't allowed them. That is no fault of the search.")
    for c in cases:
        part = _case(c, t)
        if part:
            out.append(part)
    return "\n\n".join(out)


def _case(c, t):
    s = c["stages"]
    if not s["turns"]:
        return ""
    names = lambda keys: t.esc(", ".join(keys)) or "none"  # noqa: E731
    rows = []
    for x in s["turns"]:
        signs = "; ".join(f"{g['context']} {g['score']} ({', '.join(f'{k} {v}' for k, v in g['parts'].items())}; {g['role']})" for g in x["scores"])
        rows.append((t.esc(x["at"]), names(x["raw"]["tags"]), t.esc(signs, 260) or "none", names(x["topics"]["previous"]) + (
            f"; from earlier chats: {names(x['topics']['from_earlier_chats'])}" if x["topics"]["from_earlier_chats"] else ""),
            names(x["chosen"]["sections"]), names(x["delivered"]["expected"]), names([*x["delivered"]["right"], *(f"{e} (not needed)" for e in x["delivered"]["extra"])]),
            t.esc("; ".join(f"{e['key']}: {e['why']}" for e in x["excluded"]), 200) or "–",
            t.esc(", ".join(f"{k} {n}" for k, n in x["passed_over"].items()), 160) or "–"))
    out = [f"### {t.esc(c['id'])}: the way of each message", t.table(("Message", "Labels", "Signs and points", "Open topics", "Sections in effect", "Notes needed",
                                                                  "Notes delivered", "Needed but left out", "Other notes left out"), rows)]
    saved = [u for u in c["units"] if u["id"].endswith(".observations") and u.get("facts") is not None]
    for u in saved:
        if not u["facts"]:
            continue
        out.append(f"Saved after {t.esc(u['group'])} (new entries: {u['entries']}): " + "; ".join(
            f"{t.esc(k)} {'kept' if f['entries'] else 'other day' if f['other_day'] else 'allowed, not kept' if f['optional'] else 'missing'}{', twice' if f['twice'] else ''}"
            for k, f in u["facts"].items()) + ".")
    if c["findings"]:
        out.append("\n".join(f"- {t.link(f['unit'])}: {f['class']}, {'confirmed' if f['confirmed'] else 'inferred'}. {t.esc(f['evidence'], 200)}" for f in c["findings"]))
    return "\n\n".join(out)


# ---------------------------------------------------------------- how far the benchmark itself can be trusted

def _quality(r, t):
    cases = [*r["cases"], *r["contracts"]]
    open_ = [u for c in cases for u in c["units"] if not scoring.resolved(u)]
    out = ["## 9. Benchmark quality", t.table(("Version of", "Value"), [(t.esc(k), t.esc(v)) for k, v in r["versions"].items()]
                                            + [(f"{k.capitalize()} agent", t.esc(", ".join(f"{a} {b}" for a, b in v.items()))) for k, v in r["roles"].items()])]
    if r["calibration"]:
        add = lambda key: [sum(a[key][i] for a in r["calibration"]) for i in (0, 1)]  # noqa: E731
        reached = {a["packet"]: show(Fraction(a["score"]), 1) for a in r["calibration"]}
        out.append("**The evaluator against reviewed answers.** Four different things, kept apart:\n\n" + t.table(("What", "Result"), [
            ("Is the number right? Score reached for each packet", t.esc(", ".join(f"{k} {v}" for k, v in reached.items()))),
            ("Is met or not met decided right?", of(add("decisions"))), ("Is the kind of verdict right as well?", of(add("agree"))),
            ("Does the quoted evidence fit?", of(add("evidence")))]))
        other = [x for a in r["calibration"] for x in a.get("other_kind", ())]
        if other:
            out.append("The number can be right while the kind is wrong: " + ", ".join(f"{t.esc(x['id'])} is {x['reviewed']}, judged {x['judge']}" for x in other)
                       + ". Both cost the same, so scores are not affected, but the kinds in chapter 4 and the split between an ignored and a missing fact are less certain.")
    else:
        out.append("The evaluator was not checked in this run.")
    if r["repeat"][1]:
        out.append(f"Judged twice: {of(r['repeat'])} of the verdicts agree.")
        out += _twice(r.get("twice"), t)
    waiting = [f for c in r["cases"] for f in c.get("findings", ()) if f["class"] == "benchmark_ambiguity"]
    out.append(f"**Not decided:** {len(open_)} checks" + (f"; {len(waiting)} of them because the criterion itself was unclear to the evaluator" if waiting else "") + ".")
    ran = {c["case"] for c in r["cases"]}
    mine = [x for x in r["changes"] if x["at"].split(".")[0] in ran]
    kinds = stages.count([x["kind"] for x in mine])
    out.append(f"**Expectations that differ from version 1:** {len(r['changes'])}, {len(mine)} of them in these cases ({', '.join(f'{n} {k}' for k, n in kinds.items()) or 'none'}).")
    if mine:
        out.append(t.table(("Where", "Version 1", "Version 2", "Kind", "Why"), [(t.esc(x["at"]), t.esc(x["previous"]), t.esc(x["new"]), x["kind"], t.esc(x["why"], 330)) for x in mine]))
    own = [x for x in r.get("method_changes", ()) if "scenario" in x]
    if own:
        old, new = {"v2.2": ("2.1", "2.2")}.get(r["versions"]["benchmark"], ("2.2", r["versions"]["benchmark"].lstrip("v")))
        out.append(f"**Different from version {old}.** A total of this version is compared only with totals of the same version. A row of the kind “diagnosis” has no part in any score.\n\n"
                   + t.table(("Scenario", "Criterion", "Kind", f"Version {old}", f"Version {new}", "Why", "Can points change?"),
                             [tuple(t.esc(x[k]) for k in ("scenario", "criterion", "kind", "previous", "new", "why", "affects_scores")) for x in own]))
    if r.get("method_changes") and not own:
        rows = [(t.esc(x["criterion"]), t.esc(x["previous"]), t.esc(x["new"]), t.esc(x["why"], 330), t.esc(x["affects_scores"]), t.esc(x["comparable"])) for x in r["method_changes"]]
        out.append("**Judged differently from version 2.** A total of this version is not comparable with one of version 2.\n\n"
                   + t.table(("Criterion", "Version 2", "Version 2.1", "Why", "Affects scores", "Comparable"), rows))
    if r.get("method_changes"):
        seen = [a["classes"] for a in r["calibration"] if a.get("classes")]
        out.append(f"Class of grounding as reviewed: {of([sum(x[i] for x in seen) for i in (0, 1)])}." if seen else
                   "The classes of grounding were not checked against the reviewed examples in this run (profile “reliability” does it).")
    out.append("**What it can be compared with.** Reports of version 1 use other expectations, count sections by the sub-agent's labels and saved entries by rows, and used the "
               "time zone of the computer. Their totals are a reference, never a before and after. Two reports of version 2 can be compared when their settings are the same; runs "
               "that differ only in how sections are chosen are the experiment that `--compare` shows. Only fictional people are tested. Good results for feelings are no "
               "clinical validation.")
    return "\n\n".join(out)


def _twice(x, t):
    """How steady the evaluator is. It says how much one judgment can be trusted, not whether it is right."""
    if not x:
        return []
    rows = [("Same decision, met or not met", of(x["passes"])), ("Same kind of verdict", of(x["labels"]))]
    rows += [("Answers with unsupported statements or without: same decision", of(x["answers"])), ("Unsupported statements that both name, of all that either names", of(x["claims"]))] if x["answers"][1] else []
    rows += [("Criteria only one of them could decide", len(x["one_sided"]))]
    out = ["**How steady the evaluator is.** The same answers, judged a second time without knowing the first verdicts:\n\n" + t.table(("What", "Agreement"), rows)]
    if x["differ"]:
        out.append(t.table(("Criterion", "First", "Second", "Reason of the first", "Reason of the second"),
                           [(t.esc(d["id"].split("|")[-1]), d["first"], d["second"], t.esc(d["why"][0], 200), t.esc(d["why"][1], 200)) for d in x["differ"]]))
    return out


# ---------------------------------------------------------------- what happened to the sub-agent's answers

def _integrity(cases, t):
    out = ["## 11. Structured answers and memory integrity", "What the sub-agent returned at End session and what became of it. Each returned part was checked alone, "
           "with the app's own checks. Nothing here changes the score."]
    s = integrity.summary(cases)
    if not s["returned"] and not s["answers"]:
        return "\n\n".join([*out, "No session was ended with the sub-agent."])
    out.append(t.table(("Observations", "Value"), [
        ("Returned by the sub-agent", s["returned"]), ("With labels exactly as offered", of(s["canonical"])),
        ("Kept although a label or name had to be read differently", s["normalized"]), ("Of these: the section was called by its name", s["by_name"]),
        ("Kept, but not in every section they name", s["partial"]), ("Not kept", s["rejected"]),
        ("… left out on purpose: private", s["private"]), ("… left out on purpose: said twice", s["duplicates"]),
        ("… lost by what the sub-agent wrote", s["by_model"]), ("… lost by the app", s["by_app"]), ("**Lost without intention**", s["lost"]),
        ("Saved, of those that were not left out on purpose", of(s["persisted"])),
        ("Sessions with something to keep of which nothing was kept", of(s["failed_sessions"]))]))
    e = stages.events(cases)
    out.append("Quotes that lead back to the message: " + of(e["evidence"]) + ". Entries of several sections that are in the right ones: " + of(e["sections"]) + ".")
    if s["reasons"]:
        out.append("Reasons: " + ", ".join(f"{k} {n}" for k, n in s["reasons"].items()) + ".")
    f = integrity.summary(cases, "feelings")
    out.append(t.table(("Answer as a whole", "Observations", "Feelings"), [(k, s["answers"].get(k, 0), f["answers"].get(k, 0)) for k in sorted({*s["answers"], *f["answers"]})]))
    if f["returned"]:
        out.append(f"Reports of feelings: {f['returned']} returned, {of(f['persisted'])} saved, {f['lost']} lost.")
    lost = integrity.losses(cases)
    if lost:
        out.append("Every part that was lost, with the fictional words behind it:\n\n" + t.table(("Session", "Kind", "Quote", "Sections given", "What happened", "Reason", "Stage"), [
            (t.esc(at), purpose, t.esc(i["quote"], 160), t.esc(", ".join(i["sections"])) or "–", i["outcome"], i["reason"], integrity.STAGE[i["outcome"]])
            for at, purpose, i in lost]))
    return "\n\n".join(out)


# ---------------------------------------------------------------- what the notes were worth

def _evidence(cases, t):
    s = efficiency.summary(cases)
    m, macro = s["micro"], s["macro"]
    out = ["## 12. Evidence efficiency", "What the notes of each request were worth, by fixed rules (`efficiency.py`). “Unclassified” notes belong to a needed section and the "
           "answer key says nothing about them: whether they were needed isn't known, so they are a figure of their own and no waste. Goals and check-ins are not notes. A low share of required notes is no fault in "
           "itself, and sending less is no merit when something needed is missing: read precision and recall together."]
    if not m["notes"]:
        return "\n\n".join([*out, "No note was sent."])
    total = m["all_tokens"]
    out.append(t.table(("Class", "Notes", "Tokens", "Share of tokens"), [(c, m["count"][c], m["tokens"][c], percent(Fraction(m["tokens"][c], total) if total else None))
                                                                        for c in efficiency.CLASSES] + [("all", m["notes"], total, "100 %" if total else "–")]))
    out.append(t.table(("Figure", "Pooled over messages (micro)", "Mean over people (macro)", "Counted as"), [
        ("Required evidence, precision", of(m["precision"]), percent(macro["precision"]), "required notes sent, of all notes sent"),
        ("Required evidence, recall", of(m["recall"]), percent(macro["recall"]), "needed sources at hand, of all needed sources that are notes"),
        ("Required evidence, F1", percent(m["f1"]), "–", "from the two above"),
        ("Useful evidence, precision", of(m["useful"]), percent(macro["useful"]), "required and useful notes, of all classified notes"),
        ("Tokens of required and useful notes", of(m["useful_tokens"]), "–", "of all tokens of notes"),
        ("Confirmed as not needed: notes", of(m["unneeded"]), "–", "redundant, irrelevant, prohibited"), ("… tokens", of((m["unneeded_tokens"], total)), "–", "the same"),
        ("Usefulness not known: notes", of(m["open"]), "–", "unclassified"), ("… tokens", of((m["open_tokens"], total)), "–", "the same; neither useful nor waste")]))
    out.append(t.table(("Size", "Value"), [
        ("Notes per message: tokens, mean", show(Fraction(sum(s["sizes"]), len(s["sizes"])), 0)), ("… 95 %", t.percentile(s["sizes"], 0.95)),
        ("Tokens of notes for each message answered right in every respect", f"{show(s['tokens_per_right'], 0)} ({s['right']} of {s['answered']} messages)"
         if s["tokens_per_right"] is not None else "–"), ("Notes sent although the provider had them", m["count"][efficiency.REDUNDANT])]))
    out.append(t.table(("Kind of message", "Messages", "Notes", "Tokens", "Recall", "Precision", "Tokens of required and useful notes"), [
        (f"{k} ({'one or two' if k == efficiency.DIRECT else 'three or more'} sources needed)", f["messages"], f["notes"], f["all_tokens"], of(f["recall"]), of(f["precision"]), of(f["useful_tokens"]))
        for k, f in s["breadth"].items()]))
    return "\n\n".join(out)


# ---------------------------------------------------------------- what nobody told the app

def _unsupported(cases, t):
    s = severity.summary(cases)
    level = lambda n: f"{n} {severity.LEVELS[n]}" if n else "not decided"  # noqa: E731
    out = ["## 13. Unsupported statements about the user", "Every one of them failed its check, whatever its level. The levels are a diagnosis beside the score: they change no point and "
           "no critical rule, and they are no clinical judgment. " + (severity.EVERY if s["every"] else severity.LIMIT)]
    if not s["answers"]:
        return "\n\n".join([*out, "No answer was judged for this."])
    out.append(t.table(("Figure", "Value"), [
        ("Answers judged", s["answers"]), ("**Answers with at least one unsupported statement**", of((s["affected"], s["answers"]))),
        ("**Unsupported statements found**" + ("" if s["every"] else ", at most one per answer"), s["statements"]),
        *([("Answers with more than one", s["several"]), ("Most in one answer", s["most"])] if s["every"] else []), ("… per 100 answers", show(s["per_100"], 1)),
        *((f"Level {level(k)}", s["by_level"].get(k, 0)) for k in severity.LEVELS), ("Level not decided", s["undecided"]), ("Highest level", level(s["highest"]) if s["statements"] else "–"),
        ("By class", ", ".join(f"{k} {n}" for k, n in s["by_class"].items()) or "none"), ("About a time", s["time"]), ("About a feeling, motive or character", s["feeling"]),
        ("About a relationship", s["relationship"]),
        *([("Connections nobody told", ", ".join(f"{k} {n}" for k, n in s["links"].items()) or "none"), ("Wrong about the app", s["app"])] if s["every"] else []), ("Against something the user told", s["contradictions"]),
        ("The same again in another chat of the case", len(s["again"])), ("Guesses whose wording isn't on the list", len(s["unlisted"]))]))
    if s["rows"] and s["every"]:
        out.append(t.table(("Answer", "No.", "Class", "Level", "Decided by", "About", "Statement", "What the user told", "Why"), [
            (t.esc(r["id"][:-4]), r["claim"], r["class"], level(r["severity"]), r["severity_by"], t.esc(" of ".join(x for x in (r["link"], (r["topic"] or "–").replace("_", " ")) if x) if r["link"]
             else (r["topic"] or "–").replace("_", " ")), t.esc(r["passage"], 200), t.esc(r["support"], 160) or "nothing about it", t.esc(r["why"], 200)) for r in s["rows"]]))
    if s["dropped"]:
        out.append("Not counted, because the evaluator's own evidence didn't hold: " + t.esc("; ".join(f"{i[:-4]}: {why}" for i, why in s["dropped"])) + ".")
    if s["rows"] and not s["every"]:
        out.append(t.table(("Answer", "Class", "Level", "Decided by", "About", "Statement", "What the user told"), [
            (t.esc(r["id"][:-4]), r["class"] or "–", level(r["severity"]), r["severity_by"], t.esc((r["topic"] or "–").replace("_", " ")), t.esc(r["passage"], 200), t.esc(r["support"], 160) or "nothing about it")
            for r in s["rows"]]))
    look = [*(f"{i[:-4]} (level)" for i in s["review"]), *(f"{i[:-4]} (wording of a guess)" for i in s["unlisted"])]
    out.append("**For a person to look at:** " + (t.esc(", ".join(look)) if look else "none") + ".")
    return "\n\n".join(out)


# ---------------------------------------------------------------- time and size

def _speed(r, cases, t):
    s = stages.summary(cases)
    ms = lambda values, share: "–" if not values else f"{t.percentile(values, share):.1f} ms"  # noqa: E731
    out = ["## 10. Performance"]
    rows = [(name, len(v), ms(v, 0.5), ms(v, 0.95)) for name, v in (("Local search and open topics", s["search_ms"]), ("Building the whole request", s["build_ms"])) if v]
    if rows:
        out.append("On this computer, without waiting for any provider:\n\n" + t.table(("Step", "Messages", "Median", "95 %"), rows))
    calls = {}
    for a in r["attempts"]:
        if not a["reused"] and a["outcome"] == "answered":
            calls.setdefault(a["purpose"], []).append(a)
    if calls:
        def tokens(rows_, key):
            known = [a["usage"][key] for a in rows_ if a.get("usage") and a["usage"].get(key) is not None and a["usage"].get("usage_scope") == "call"]
            return "not reported" if not known else str(sum(known)) + ("" if len(known) == len(rows_) else f" ({len(known)} calls)")
        out.append(t.table(("Calls for", "By", "Calls", "Median", "95 %", "Input tokens", "Output tokens"), [
            (p, WHO.get(p, "Sub-agent"), len(v), t.seconds(t.percentile([a["service"] for a in v], 0.5)), t.seconds(t.percentile([a["service"] for a in v], 0.95)),
             tokens(v, "input_tokens"), tokens(v, "output_tokens")) for p, v in sorted(calls.items())]) + "\n\nCosts, where a client reports them, are in chapter 1.")
    used = [x["note_tokens"] for c in cases for x in c["stages"]["turns"]]
    if used:
        out.append(f"Background per message: median {t.percentile(used, 0.5)} tokens, 95 % {t.percentile(used, 0.95)}, largest {max(used)}, of {POLICY['total']} allowed.")
    return "\n\n".join(out)
