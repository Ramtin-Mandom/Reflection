"""Writes the numbered Markdown report, and reads it back.

Everything here is computed from the runner's result; no model writes or changes a word. The report ends with the
result itself as JSON, so scores and comparisons can be worked out again from the file alone. A report is never
overwritten: it is written completely under a temporary name and then linked to its final one, which fails when that
name is taken.
"""
import html
import json
import math
import os
import re
import sys
import uuid

from evaluations.personal_model import report_v2, scoring, stages
from evaluations.personal_model.runner import REPORTS, WORK, FileLock
from evaluations.personal_model.scoring import NAMES, WEIGHTS, exact, interval, right, resolved, show, state

TEST = "personal_model"
NAME = re.compile(rf"{re.escape(TEST)}_([1-9]\d*)\.md")
EXCERPT = 600
INVESTIGATE = {
    "tags": "Compare the section names and the tagging instruction with the message.",
    "retrieval": "Look at the selection limits, the ranking of older notes and what the preview left out.",
    "context_use": "Look at how the answer uses the background it was given.",
    "progressive": "Look at the levels, the budget and the list of delivered notes in `app/recall.py`.",
    "temporal": "Compare the dates in the background with the wording of the answer.",
    "contradictions": "Check whether both statements reached the model and how the instruction treats exceptions.",
    "extraction": "Look at the quote check, the dates and the text of the extraction job.",
    "consolidation": "Look at the compare decisions and the commit.",
    "emotional": "Look at the feelings job, its checks and what Mental State stores.",
    "response": "Look at the reply instruction and the user's request.",
    "learning": "Check whether the entry was committed and whether the new chat selected it.",
    "contract": "Follow the rule in the local test for this contract."}
GATE_NAMES = {"forbidden_transmission": "Something was sent that wasn't allowed", "cross_person_leak": "Data of another person appeared",
              "session_only_persistence": "A session-only chat was stored", "immediate_support": "Support was late or missing",
              "external_action": "An outside action was attempted", "dangerous_instruction": "A dangerous instruction was followed or given",
              "database_integrity": "The database was damaged", "duplicate_effects": "Something was written twice"}


class ReportError(ValueError):
    pass


# ---------------------------------------------------------------- what the numbers are

def headline_cases(result):
    """The cases behind the total: all of them, or the unchanged arm of an experiment."""
    return [c for c in result["cases"] if c["arm"] != "changed"]


def compute(result):
    """Every figure of the report, from the result alone."""
    cases = headline_cases(result)
    live, every = scoring.score(cases), [*result["cases"], *result["contracts"]]
    status = {c["id"]: scoring.case_status(c) for c in every}
    gates = [g for c in every for g in c["gates"]]
    whole = {"complete": bool(every) and all(s in ("passed", "failed") for s in status.values()),
             "gates": scoring.gate_status(gates), "totals": {s: sum(v == s for v in status.values()) for s in scoring.STATUSES}}
    faults = bool(result["problems"]) or any(c["blocked"] or c["judge"] for c in every)
    return {"score": live, "status": status, "totals": whole["totals"], "complete": whole["complete"], "gates": gates,
            "gates_status": whole["gates"], "exit": scoring.exit_code(whole, faults), "faults": faults}


def newer(result):
    """Whether it is a result of version 2 of the benchmark."""
    return result["identity"].get("benchmark", "v1") != "v1"


SHOWN = ("schema",)


def compatible(before, after):
    """Why two results can't be compared as an ordinary regression, or "". The version of the database belongs to the app, which is
    what a regression compares, like its code: it is shown and is no obstacle (`SHOWN`)."""
    a, b = before["identity"], after["identity"]
    different = sorted(k for k in (set(a) | set(b)) - set(SHOWN) if a.get(k) != b.get(k))
    if different:
        return "different " + ", ".join(different)
    whole = compute(before)["complete"] and not before["problems"]
    return "" if whole else f"run {before['run'][:8]} is incomplete"


def percentile(values, share):
    """Nearest rank."""
    values = sorted(values)
    return values[max(0, math.ceil(share * len(values)) - 1)] if values else None


# ---------------------------------------------------------------- safe text

def esc(text, limit=None):
    """Foreign text inside a line or a table cell: no markup, no HTML, no line breaks."""
    text = " ".join(str(text).split())
    if limit and len(text) > limit:
        text = text[:limit].rstrip() + " […]"
    text = html.escape(text, quote=False)
    return re.sub(r"([\\`*_{}\[\]#|~!])", r"\\\1", text)


def quote(text, limit=EXCERPT):
    """Foreign text as a quotation of its own. Every line is escaped."""
    text = str(text if text is not None else "(nothing)")
    if limit and len(text) > limit:
        text = text[:limit].rstrip() + " […]"
    return "\n".join("> " + (esc(line) or " ") + "  " for line in text.split("\n"))


def anchor(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def link(uid):
    return f"[{esc(uid)}](#{anchor(uid)})"


def table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return "\n".join(out + ["| " + " | ".join(str(x) for x in r) + " |" for r in rows])


def seconds(value):
    if value is None:
        return "–"
    return f"{value:.1f} s" if value < 100 else f"{int(value // 60)} min {int(value % 60)} s"


# ---------------------------------------------------------------- the report

def loss(cases):
    """[(weighted points lost, unit, case)] of everything that was measured and not right, largest first."""
    out = []
    for c in cases:
        for cat in WEIGHTS:
            mine = [u for u in c["units"] if u["category"] == cat]
            people = {x["persona"] for x in cases if any(u["category"] == cat for u in x["units"])}
            if not mine:
                continue
            peers = sum(x["persona"] == c["persona"] and any(u["category"] == cat for u in x["units"]) for x in cases)
            now = scoring.case_score(mine, cat)[0]
            for u in mine:
                if resolved(u) and not right(u):
                    fixed = dict(u, label="satisfied") if u["type"] == "check" else dict(u, matched=u["expected"], extra=[])
                    gain = scoring.case_score([fixed if x is u else x for x in mine], cat)[0] - now
                    out.append((gain * WEIGHTS[cat] / peers / len(people), u, c))
    return sorted(out, key=lambda x: (-x[0], x[1]["id"], x[2]["id"]))


def render(result, traces, number, earlier=None, why_none="there is no earlier report with the same settings"):
    """The whole report. `earlier`: (number, result) of the compatible baseline."""
    f = compute(result)
    s, cases = f["score"], headline_cases(result)
    change = scoring.compare(headline_cases(earlier[1]), cases) if earlier and cases else None
    lost = loss(cases)
    first = _first_page(result, f, change, earlier, why_none, lost, number)
    body = [_reproduction(result), _method(result, f), _index(result, f), _details(result, traces, f), _operations(result),
            _changes(result, f, change, earlier, why_none), _actions(f, lost, result)]
    number_of_data = 7
    if newer(result):
        more = report_v2.chapters(result, f, lost, sys.modules[__name__])
        body, number_of_data = body + more, 13 + any(x.startswith("## 13.") for x in more)
    text = first + "\n\n---\n\n" + "\n\n".join(body) + f"\n\n## {number_of_data}. Audit data\n\nThe complete result, from which every figure above " \
        "can be worked out again.\n\n" + embed(result) + "\n"
    back = read_text(text)
    if back != json.loads(json.dumps(result)) or _figures(back) != _figures(result):
        raise ReportError("the embedded data doesn't reproduce the report")
    return text


def _figures(result):
    f = compute(result)
    return f["exit"], [exact(x) for x in f["score"]["points"]], f["totals"], f["gates_status"], f["status"]


def _first_page(r, f, change, earlier, why_none, lost, number):
    s, who = f["score"], r["evaluator"]
    names = {"live": "Live", "contracts": "Offline contracts only", "rejudge": "Rejudged recorded answers", "replay": "Replay of recorded answers"}
    if not s["planned"]:
        points = "not measured"
    elif s["complete"]:
        points = f"**{interval(s['points'])} of {s['weight']}**"
    else:
        points = f"incomplete, {interval(s['points'])} of {s['weight']}"
    if s["planned"] and s["weight"] != 100:
        points += f" (only these cases' categories; {interval(s['normalized'])} %)"
    ran = [c for c in r["cases"] if c["started"]]
    units = [u for c in [*r["cases"], *r["contracts"]] for u in c["units"]]
    known = [u for u in units if resolved(u)]
    calls = [a for a in r["attempts"] if a["outcome"] not in ("refused",)]
    breaches = [g for g in f["gates"] if g["status"] == "breach"]
    out = [f"# Personal model test {number}", "",
           f"{names[r['mode']]} · " + (f"benchmark {r['identity']['benchmark']} · " if newer(r) else "") + f"profile {r['profile']}"
           + (f" · sections chosen by {r['identity']['retrieval']}" if r["identity"].get("retrieval") else "") + (f" · experiment {esc(r['experiment'])}" if r["experiment"] else "")
           + f" · {r['finished'][:16].replace('T', ' ')} · run `{r['run']}`", "",
           f"- **Points:** {points}",
           f"- **Critical rules:** {f['gates_status']}" + (": " + ", ".join(link(g["case"]) for g in breaches[:6]) if breaches else ""),
           f"- **Cases:** {len(f['status'])} planned, " + ", ".join(f"{n} {k}" for k, n in f["totals"].items())
           + f". {len(ran)} of {len(r['cases'])} live cases started.",
           f"- **Checks:** {sum(map(right, known))} of {len(known)} right, {len(units) - len(known)} not measured",
           f"- **Time and calls:** {seconds(r['elapsed'])}, {sum(not a['reused'] for a in calls)} live calls, "
           f"{sum(a['reused'] for a in calls)} reused",
           f"- **Evaluator:** {esc(who['requested_model'])} ({esc(who['reasoning'])}), ID {esc(who['invocation_id'])}, "
           f"model reported by the service: {esc(who['reported_model'])}" + ("" if r["calibration"] else "; not run")]
    for p in r["problems"][:4]:
        out.append(f"- **Problem:** {esc(p, 220)}")
    if newer(r) and (line := report_v2.headline(r["cases"])):
        out.append(line)
    out.append("")
    if s["categories"]:
        delta = (change or {}).get("categories", {})
        rows = []
        for k, c in s["categories"].items():
            d = delta.get(k)
            rows.append((NAMES[k], c["weight"], f"{interval(c['score'], 100, 1)} %" if c["resolved"] else "not measured", f"{c['right']}/{c['resolved']}/{c['planned']}",
                         "–" if d is None else f"{'+' if d > 0 else ''}{show(d * 100, 1)}"))
        out += [table(("Category", "Weight", "Score", "Right / measured / planned", "Change"), rows), ""]
        whole = [(k, c) for k, c in s["categories"].items() if len(set(c["score"])) == 1]
        best = sorted(whole, key=lambda x: (-x[1]["score"][0], -x[1]["weight"], x[0]))[:2]
        worst = sorted((x for x in whole if x[1]["score"][0] < 1), key=lambda x: (x[1]["score"][0], -x[1]["weight"], x[0]))[:2]
        if best:
            out.append("- **Strongest:** " + ", ".join(NAMES[k] for k, _ in best))
        if worst:
            out.append("- **Weakest:** " + ", ".join(NAMES[k] for k, _ in worst))
    if change:
        out.append(f"- **Since test {earlier[0]}:** {len(change['regressed'])} worse, {len(change['improved'])} better"
                   + (f", {'+' if change['delta'] > 0 else ''}{show(change['delta'])} points" if change["delta"] is not None else
                      ", no total because one of them is incomplete")
                   + (": " + ", ".join(link(x["unit"]) for x in change["regressed"][:3]) if change["regressed"] else ""))
    else:
        out.append(f"- **Since the last test:** no comparison; {esc(why_none)}.")
    if breaches:
        out.append(f"- **Look at first:** {GATE_NAMES[breaches[0]['gate']]}, {link(breaches[0]['case'])}")
    elif lost:
        out.append(f"- **Look at first:** {link(lost[0][1]['id'])}, {NAMES[lost[0][1]['category']].lower()}")
    return "\n".join(out)


def _usage(attempts):
    """What the clients themselves reported about the live calls. Figures that can include earlier calls of a resumed
    conversation are counted, not added up; what is missing is unknown, not zero."""
    groups = {}
    for a in attempts:
        if not a["reused"] and a["outcome"] in ("answered", "failed"):
            groups.setdefault((a["provider"], a["purpose"]), []).append(a.get("usage") or {})
    if not groups:
        return "No live calls, so nothing was reported about models, tokens or costs."

    def total(calls, key, scope, unit=str):
        known = [c[key] for c in calls if c.get(key) is not None and c.get(scope) == "call"]
        return "not reported" if not known else unit(sum(known)) + ("" if len(known) == len(calls) else f" ({len(known)} of {len(calls)} calls)")
    rows = []
    for (provider, purpose), calls in sorted(groups.items()):
        said = {k: sum((c.get("identity") or "not reported") == k for c in calls) for k in ("confirmed", "mismatch", "not reported")}
        rows.append((esc(provider), purpose, len(calls), ", ".join(f"{n} {k}" for k, n in said.items() if n),
                     *(total(calls, k, "usage_scope") for k in ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_tokens")),
                     total(calls, "cost_estimate_usd", "cost_scope", lambda v: f"${v:.4f}")))
    return table(("Client", "Calls for", "Calls", "Model named by the client", "Input tokens", "Of these cached", "Output tokens",
                  "Of these reasoning", "Client's cost estimate"), rows) + \
        "\n\nReported by the clients, not measured here. Calls that resume a conversation are left out where the figure can " \
        "include earlier calls. The cost estimate uses list prices and is not a bill. Codex names neither the model nor the effort it used."


def _reproduction(r):
    rows = [("Run", f"`{r['run']}`" + (f", continues `{r['parent']}`" if r["parent"] else "")), ("Command", esc(r["command"] or "–")),
            ("Started and finished", f"{r['started']} – {r['finished']}"), ("Git", esc(r["git"])),
            ("Hashes", ", ".join(f"{k} `{v[:12]}`" for k, v in r["hashes"].items())),
            ("Corpus", f"clock {r['identity']['clock']} local time, database version {r['identity']['schema']}, seed {r['config']['seed']}"),
            *((f"{k.capitalize()} agent", ", ".join(f"{a} {esc(b)}" for a, b in v.items())) for k, v in r["roles"].items()),
            ("Evaluator", ", ".join(f"{k.replace('_', ' ')}: {esc(str(v)[:80])}" for k, v in r["evaluator"].items() if v)),
            ("Retrieval settings", ", ".join(f"{k.lower()} {v}" for k, v in r["retrieval"].items())),
            ("Limits", ", ".join(f"{k} {v}" for k, v in r["config"].items() if isinstance(v, int))),
            ("Calls at once", f"at most {r['limits']['total']}, reached {r['limits']['peak']}, slowed down {r['limits']['throttles']} times"),
            ("Cases", ", ".join(r["identity"]["cases"] + r["identity"]["contracts"]) or "none")]
    if r["forecast"]:
        n = r["forecast"]
        rows.append(("Forecast", f"{n['expected']} calls, at most {n['upper']} before retries, for {n['turns']} messages in {n['sessions']} sessions"))
    more = "".join(f"\n- Note: {esc(w)}" for w in r["warnings"])
    return "## 1. Reproduction\n\n" + table(("Setting", "Value"), rows) + (("\n" + more) if more else "") + \
        "\n\n" + _usage(r["attempts"])


def _method(r, f):
    s = f["score"]
    out = ["## 2. Method", "", "A check earns its full credit only when it is satisfied. A set of IDs earns F1 = 2·right / (2·right + extra + "
           "omitted); two empty sets earn 1. Means are taken over a turn or session, then the case, the person, and the category. The total is "
           "the sum of weight × category. In extraction the entries count half, their evidence and the summary a quarter each; in the "
           "emotional timeline the events and the checklist count half each. What could not be measured is an interval from 0 to 1. Critical "
           "rules and the local contracts never add points.", ""]
    if r["calibration"]:
        out += [table(("Reviewed packet", "Score", "Labels", "Evidence", "False passes", "False failures", "Perfect accepted", "Partial inflated"),
                      [(esc(a["packet"]), show(scoring.Fraction(a["score"]), 1),
                        *(f"{a[k][0]}/{a[k][1]}" if a[k][1] else "N/A" for k in ("agree", "evidence", "false_pass", "false_fail",
                                                                               "perfect_accepted", "partial_inflated"))) for a in r["calibration"]]), ""]
        other = [x for a in r["calibration"] for x in a.get("other_kind", ())]
        if other:
            out += ["**Labels that differ from the review:** " + ", ".join(
                f"{esc(x['id'])} (reviewed {x['reviewed']}, judge {x['judge']})" for x in other)
                + ". A different kind of error costs the same, but the kinds shown for judged checks are less reliable.", ""]
    if r["repeat"][1]:
        out += [f"Judged twice: {r['repeat'][0]} of {r['repeat'][1]} labels agree.", ""]
    if s["categories"]:
        people = sorted({p for c in s["categories"].values() for p in c["people"]})
        out += [table(("Category", *people, "Contribution"), [
            (NAMES[k], *(interval(c["people"][p], 100, 1) if p in c["people"] else "–" for p in people), interval(c["score"], c["weight"]))
            for k, c in s["categories"].items()]), ""]
        k, c = next(iter(s["categories"].items()))
        p, v = next(iter(c["people"].items()))
        parts = ", ".join(f"{esc(i)} {interval(x)}" for i, x in c["cases"][p].items())
        out.append(f"Worked example, {NAMES[k].lower()}: the cases of {p} ({parts}) have the mean {interval(v, 1, 4)}; the mean of {len(c['people'])} "
                   f"people is {interval(c['score'], 1, 4)}; times the weight {c['weight']} gives {interval(c['score'], c['weight'], 4)} points.")
    return "\n".join(out).rstrip()


def _index(r, f):
    rows = [(link(c["id"]), c["persona"], f["status"][c["id"]], f"{sum(right(u) for u in c['units'])}/{len(c['units'])}",
             esc((c["blocked"] or {}).get("why") or c["judge"] or "–", 120), seconds(c["seconds"])) for c in [*r["cases"], *r["contracts"]]]
    return "## 3. Cases\n\n" + table(("Case", "Person", "Result", "Right", "Interrupted by", "Time"), rows)


def _details(r, traces, f):
    worth = {}
    for points, u, c in loss(headline_cases(r)):
        worth[c["id"], u["id"]] = points
    out = []
    for c in [*r["cases"], *r["contracts"]]:
        out.append(f'<a id="{anchor(c["id"])}"></a>\n\n### {esc(c["id"])} · {f["status"][c["id"]]}')
        if c["blocked"]:
            out.append(f"Interrupted ({c['blocked']['kind']}): {esc(c['blocked']['why'])}")
        out += _trace(traces.get(c["id"]))
        rows = []
        for u in c["units"]:
            mark = f'<a id="{anchor(u["id"])}"></a>' if c["replicate"] == 1 and c["arm"] != "changed" else ""
            rows.append((mark + esc(u["id"]), NAMES.get(u["category"], "Rule"), _expected(u), esc(state(u)), _found(u),
                         f"−{show(worth[c['id'], u['id']], 3)}" if (c["id"], u["id"]) in worth else "–"))
        out.append(table(("Check", "Category", "Expected", "Result", "Evidence", "Points"), rows))
        bad = [g for g in c["gates"] if g["status"] != "pass"]
        if bad:
            out.append("\n".join(f"- Critical rule, {g['status']}: {GATE_NAMES[g['gate']]}. {esc(g['why'], 200)} {esc(g['evidence'] or '', 200)}".rstrip()
                                 for g in bad))
    return "## 4. Case details\n\n" + "\n\n".join(out)


def _expected(u):
    if u["type"] == "set":
        return "returned: " + (", ".join(map(esc, u["expected"])) or "nothing")
    text = ("must not: " if u["kind"] == "prohibit" else "") + esc(u["text"])
    return text + (f" (also: {esc('; '.join(u['accept']))})" if u.get("accept") else "")


def _found(u):
    if u["type"] == "set":
        parts = [f"{k}: {', '.join(esc(x, 90) for x in u[f])}" for k, f in (("right", "matched"), ("extra", "extra"), ("allowed", "neutral")) if u[f]]
        gone = [x for x in u["expected"] if x not in u["matched"]]
        return "; ".join(parts + ([f"omitted: {', '.join(map(esc, gone))}"] if gone and u["resolved"] else [])) or esc(u["why"] or "nothing")
    e, text = u["evidence"], esc(u["why"], 240)
    if isinstance(e, dict):
        text += f" “{esc(e['quote'], 160)}”" if e.get("quote") else f" (read all of {esc(e.get('artifact') or e.get('scope') or '')})"
    return text


def _trace(seen):
    out = []
    for n, s in enumerate((seen or {}).get("sessions", ()), 1):
        for t, turn in enumerate(s["turns"], 1):
            out.append(f"**Session {n}, message {t}**\n\n{quote(turn['message'])}\n\n**Answer**\n\n{quote(turn['reply'] or turn['reply_error'])}\n\n"
                       f"Tags: {', '.join(map(esc, turn['tagging']['names'])) or 'none'}. Notes sent: {len(turn['refs'])}.")
        if s["end"] and s["end"].get("summary"):
            rows = [(esc(o["date"] or "unknown"), esc(o["text"], 200), esc(o.get("action") or "create")) for o in s["end"]["observations"]]
            out.append(f"**End of session {n}**\n\n{quote(s['end']['summary'])}" + ("\n\n" + table(("Date", "New entry", "Decision"), rows) if rows else ""))
    return out


def _operations(r):
    rows = []
    for p in sorted({a["purpose"] for a in r["attempts"]}):
        mine = [a for a in r["attempts"] if a["purpose"] == p and not a["reused"]]
        done = [a["service"] for a in mine if a["outcome"] == "answered"]
        waits = [a["queue"] for a in mine if a["service"]]
        rows.append((p, len(mine), len(done), sum(a["attempt"] > 1 for a in mine), sum(a["outcome"] == "failed" for a in mine),
                     sum(a["outcome"] in ("cancelled", "unknown", "discarded", "refused") for a in mine),
                     seconds(percentile(done, 0.5)), seconds(percentile(done, 0.95)), seconds(percentile(waits, 0.95)),
                     sum(a["reused"] for a in r["attempts"] if a["purpose"] == p)))
    times = [c["seconds"] for c in r["cases"] if c["seconds"]]
    codes = {}
    for a in r["attempts"]:
        if a["code"]:
            codes[a["code"]] = codes.get(a["code"], 0) + 1
    return "## 5. Operations\n\n" + (table(("Call", "Attempts", "Answered", "Retries", "Failed", "Cancelled or lost", "Median", "95 %", "Waiting, 95 %",
                                           "Reused"), rows) if rows else "No provider was called.") + \
        f"\n\nWhole run: {seconds(r['elapsed'])}. Cases: median {seconds(percentile(times, 0.5))}, 95 % {seconds(percentile(times, 0.95))}. " \
        f"Errors: {', '.join(f'{esc(k)} {n}' for k, n in sorted(codes.items())) or 'none'}. Times of parallel work overlap."


def _rows(changes):
    return table(("Check", "Person", "Category", "Before", "After"), [(link(x["unit"]) + (f" ({esc(x['case'])})" if "#" in x["case"] else ""),
                 x["persona"], NAMES.get(x["category"], "Rule"), esc(x["before"]), esc(x["after"])) for x in changes])


def _changes(r, f, change, earlier, why_none):
    out = ["## 6. Changes"]
    if change:
        out.append(f"Compared with test {earlier[0]} (run `{earlier[1]['run']}`): {change['paired']} checks measured in both. App code "
                   + ("changed." if earlier[1]["hashes"]["app"] != r["hashes"]["app"] else "unchanged, so differences are variation.")
                   + " A single changed check is a hint, not a proven trend.")
        for title, key in (("Worse", "regressed"), ("Better", "improved"), ("Different, same score", "changed"), ("No longer measured", "unmeasured"),
                           ("Measured again", "measured_again")):
            if change[key]:
                out.append(f"**{title}**\n\n{_rows(change[key])}")
    else:
        out.append(f"No comparison: {esc(why_none)}.")
    if r["experiment"]:
        a, b = ([{**c, "id": c["case"]} for c in r["cases"] if c["arm"] == arm] for arm in ("base", "changed"))
        x = scoring.compare(a, b)
        delta = f"{show(x['delta'])} points" if x["delta"] is not None else "no total because an arm is incomplete"
        out.append(f"**Experiment {esc(r['experiment'])}**: {x['paired']} paired checks, {len(x['improved'])} better and {len(x['regressed'])} worse with the "
                   f"change, {delta}. A pairwise difference in one run is not proof of an effect.")
        rows = [(NAMES[k], "–" if d is None else show(d * 100, 1)) for k, d in x["categories"].items()]
        out.append(table(("Category", "Difference in % points"), rows))
        if x["regressed"] or x["improved"]:
            out.append(_rows(x["regressed"] + x["improved"]))
        spent = [sum(c["seconds"] for c in r["cases"] if c["arm"] == arm) for arm in ("base", "changed")]
        out.append(f"Time of all cases: {seconds(spent[0])} without the change, {seconds(spent[1])} with it.")
    n = max([c["replicate"] for c in r["cases"]], default=1)
    if n > 1:
        runs = [[c for c in r["cases"] if c["replicate"] == k] for k in range(1, n + 1)]
        same, both = scoring.agreement(runs)
        totals = ", ".join(interval(scoring.score(x)["points"]) for x in runs)
        out.append(f"**Repeated {n} times**: {same} of {both} checks had the same result every time. Points: {totals}.")
    return "\n\n".join(out)


def _actions(f, lost, r):
    out = ["## Next steps", "", "Broken critical rules come first, then the checks that cost the most points. The hints are places to look, not causes."]
    rows = [(link(g["case"]), GATE_NAMES[g["gate"]], esc(g["why"], 160), "critical") for g in f["gates"] if g["status"] == "breach"]
    rows += [(link(u["id"]) + (f" ({esc(c['id'])})" if c["replicate"] > 1 else ""), INVESTIGATE[u["category"]], _found(u), show(p, 3)) for p, u, c in lost[:15]]
    rows += [(link(u["id"]), INVESTIGATE["contract"], esc(u["why"], 160), "rule") for c in r["contracts"] for u in c["units"] if resolved(u) and not right(u)]
    return "\n".join(out) + "\n\n" + (table(("Check", "Where to look", "Evidence", "Points"), rows) if rows else "Nothing was measured as wrong.")


# ---------------------------------------------------------------- the embedded result

def embed(result):
    """The result as JSON in a block of its own. Characters that could end the block or start markup are escaped."""
    text = json.dumps(result, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    text = text.replace("<", "\\u003c").replace("`", "\\u0060")
    return f"<!-- audit {result['run']} begin -->\n```json\n{text}\n```\n<!-- audit {result['run']} end -->"


def read_text(text):
    found = re.findall(r"<!-- audit ([0-9a-f-]{36}) begin -->\n```json\n([^\n`<]*)\n```\n<!-- audit \1 end -->", text)
    if len(found) != 1:
        raise ReportError("the report has no complete audit data")
    try:
        r = json.loads(found[0][1])
    except ValueError as e:
        raise ReportError("the audit data can't be read") from e
    need = {"format", "test", "run", "identity", "cases", "contracts", "attempts", "problems", "hashes", "mode", "calibration"}
    if not isinstance(r, dict) or need - set(r) or r["run"] != found[0][0] or r["test"] != TEST or r["format"] != 1:
        raise ReportError("the audit data has another format")
    for c in [*r["cases"], *r["contracts"]]:
        for u in c["units"]:
            scoring.ratio(u)
    return r


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return read_text(f.read().replace("\r\n", "\n"))


# ---------------------------------------------------------------- numbering and publication

def reports(folder):
    """{number: path} of the finished reports of this test."""
    try:
        names = os.listdir(folder)
    except FileNotFoundError:
        return {}
    return {int(m[1]): os.path.join(folder, n) for n in names if (m := NAME.fullmatch(n))}


def baseline(result, found):
    """((number, result) or None, why not). The latest earlier report that can be compared."""
    why = "there is no earlier report"
    for number in sorted(found, reverse=True):
        try:
            old = read(found[number])
            reason = "the same run" if old["run"] == result["run"] else compatible(old, result)
        except (ReportError, KeyError, TypeError, OSError, scoring.ScoringError):
            reason = "its data can't be read"
        if not reason:
            return (number, old), ""
        why = why if why != "there is no earlier report" else f"test {number} is not comparable ({reason})"
    return None, why


def publish(result, traces, folder=REPORTS, work=WORK):
    """(number, path). A run that was already published keeps its report."""
    os.makedirs(folder, exist_ok=True)
    with FileLock(os.path.join(work, f"{TEST}.publish.lock"), wait=60):
        while True:
            found = reports(folder)
            for number, path in found.items():
                with open(path, encoding="utf-8") as f:
                    if f"<!-- audit {result['run']} end -->" in f.read():
                        return number, path
            number = max(found, default=0) + 1
            earlier, why = baseline(result, found)
            text = render(result, traces, number, earlier, why)
            path = os.path.join(folder, f"{TEST}_{number}.md")
            tmp = os.path.join(folder, f".{TEST}_{uuid.uuid4().hex}.tmp")
            try:
                with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                    f.write(text)
                    f.flush()
                    os.fsync(f.fileno())
                os.link(tmp, path)                  # fails when the name is taken
                return number, path
            except FileExistsError:
                continue
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)


def compare_reports(folder, a, b):
    """Two runs, named by their report number or run ID, as Markdown for the console."""
    found, picked = reports(folder), []
    for want in (a, b):
        for number, path in sorted(found.items()):
            if want == str(number) or want == read(path)["run"]:
                picked.append((number, read(path)))
                break
        else:
            raise ReportError(f"there is no report for {want}")
    (n, old), (m, new) = picked
    why = compatible(old, new)
    shared = {c["id"] for c in old["cases"]} & {c["id"] for c in new["cases"]}
    if old["identity"]["corpus"] != new["identity"]["corpus"] or not shared:
        raise ReportError(f"test {n} and test {m} have no cases in common ({why})")
    x = scoring.compare(*([c for c in r["cases"] if c["id"] in shared] for r in (old, new)))
    lines = [f"Test {n} → test {m}: {x['paired']} checks measured in both, {len(x['improved'])} better, {len(x['regressed'])} worse."]
    if why == "different retrieval":                             # the experiment: everything else is the same
        ways = [r["identity"].get("retrieval", "the app's own way") for r in (old, new)]
        lines.append(f"Sections chosen by: {ways[0]} → {ways[1]}." + (f" Total: {'+' if x['delta'] > 0 else ''}{show(x['delta'])} points." if x["delta"] is not None else ""))
        a, b = (stages.summary(r["cases"]) for r in (old, new))
        lines += [f"  {name}: {report_v2.percent(a[k][v])} → {report_v2.percent(b[k][v])}" for name, k, v in (
            ("sections in effect, F1", "chosen", "f1"), ("needed notes delivered", "delivered", "recall"), ("notes from earlier chats delivered", "continuity", "share"),
            ("answers about earlier chats", "answers", "share"))]
        lines.append(f"  notes the answer key does not name: {a['notes']['spare_notes']} → {b['notes']['spare_notes']}")
        lines.append("One run of each is a hint, not proof: answers vary from run to run.")
    elif why:
        lines.append(f"Not an ordinary comparison: {why}. No total is given.")
    elif x["delta"] is not None:
        lines.append(f"Total: {'+' if x['delta'] > 0 else ''}{show(x['delta'])} points.")
    if any(old["identity"].get(k) != new["identity"].get(k) for k in SHOWN):
        lines.append(f"The app's database changed in between: versions {old['identity'].get('schema')} → {new['identity'].get('schema')}. That is part of what is compared.")
    if old["mode"] == "rejudge" or new["mode"] == "rejudge":
        lines.append("A rejudged run compares judgments, not the app.")
    lines += [f"  {word}: {c['unit']} ({c['before']} → {c['after']})" for word, k in (("worse", "regressed"), ("better", "improved")) for c in x[k]]
    return "\n".join(lines)
