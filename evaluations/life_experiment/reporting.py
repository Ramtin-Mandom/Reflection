"""Writes the numbered report and compares recorded runs. Everything is computed from the runner's result; no model writes a word of it. The report ends with
that result as JSON, so every figure can be worked out again from the file alone. A report is never overwritten."""
import json
import os
import re
import uuid

from evaluations.life_experiment import checks, corpus, scoring
from evaluations.life_experiment.corpus import SUITES, WEIGHTS
from evaluations.life_experiment.runner import FORMAT, REPORTS, TEST, WORK
from evaluations.pattern_detective.reporting import SAME, points
from evaluations.personal_model.reporting import ReportError, embed, esc, percentile, table
from evaluations.personal_model.runner import FileLock

NAME = re.compile(rf"{TEST}_([1-9]\d*)\.md")
TAGS = {"D": "Decision", "E": "Evidence", "I": "Interpretation", "U": "User control", "L": "Lifecycle", "R": "Reuse"}
AGAIN = "python -m evaluations.life_experiment --case {}"


def losses(cases):
    """Every check that lost points: [{"case", "id", "tag", "step", "stage", "points", ...}], the first failing one of a case first."""
    out = []
    for c in cases:
        order = {s: n for n, s in enumerate(dict.fromkeys(r["step"] for r in c["rows"]))}
        told = {t: [r for r in c["rows"] if r["tag"] == t and r["state"] != "not_reached"] for t in c["tags"]}
        whole, mine = sum(WEIGHTS[t] for t in c["tags"]), []
        for r in c["rows"]:
            if r["state"] == "scored" and r["score"] < 1 or r["state"] == "not_reached" and not told[r["tag"]]:
                n = len(told[r["tag"]]) or sum(x["tag"] == r["tag"] for x in c["rows"])
                mine.append({**r, "case": c["id"], "points": 100 * WEIGHTS[r["tag"]] / whole / n})
        out += sorted(mine, key=lambda r: (order[r["step"]], r["state"] == "not_reached", corpus.STAGES.index(r["stage"]) if r["stage"] in corpus.STAGES else 99))
    return out


def first(result):
    """The lines somebody reads first, also on the console."""
    d, cases = result["decision"], result["cases"]
    diagnostic = result["profile"] in ("case", "reliability", "holdout") or result["mode"] == "rejudge"
    total = next(iter(d["suites"].values())) if len(d["suites"]) == 1 else d["overall"]
    where = f"stopped after {d['failed'][0].capitalize()}" if d["not_run"] else f"{sum(not c['blocked'] for c in cases)} of {len(result['planned'])} complete"
    lines = [d["verdict"] + (f" · {points(total)} / 100" if total else "") + (f" · {d['band']}" if d["band"] else "") + f" · {where}" + (" · a diagnosis, certifies nothing" if diagnostic else "")]
    for s, ids in result["scheduled"].items():
        ran = [c for c in cases if c["suite"] == s]
        done = len({c["case"] for c in ran if not c["blocked"]})
        lines.append(f"{s.capitalize()}: " + (f"{points(d['suites'][s])} / 100, floor {SUITES[s]}" + (", below it" if s in d["failed"] else "") + f", {done} of {len(ids)} complete" if ran and s not in d["not_run"] else f"not_run, 0 of {len(ids)} started"))
    if result["profile"] in ("full", "progressive"):
        lines.append("Overall: " + (points(d["overall"]) + " / 100" if d["overall"] else "unavailable"))
    if lost := losses(cases):
        lines.append(f"First loss: {lost[0]['case']} · {lost[0]['stage']}" + ("" if result["sealed"] else f" · {lost[0]['what'][:110]}"))
    bad = [f"{checks.GATES[k]}: {v}" for k, v in d["gates"].items() if v != "passed"]
    lines.append("Critical rules: " + ("all verified" if not bad else "; ".join(bad)))
    open_ = sum(r["state"] == "unresolved" for c in cases for r in c["rows"])
    times, u = [c["seconds"] for c in cases if not c["blocked"]], result["usage"]
    n = lambda x: "not reported" if x is None else f"{x:,.0f}"  # noqa: E731
    lines.append(f"Unresolved checks: {open_}. Time: {result['seconds']:.0f} s in all" + (f", a case {percentile(times, .5):.0f} s, the longest {max(times):.0f} s" if times else "") + f". Calls: {result['calls']['app']} by the app, {result['calls']['evaluator']} by the evaluator.")
    lines.append(f"Reported tokens: app {n(u['agents']['total_tokens'])} ({u['agents']['without_usage']} calls reported none), evaluator {n(u['evaluator']['total_tokens'])} ({u['evaluator']['without_usage']} reported none).")
    lines += [f"Ended early: {result['halted']}"] if result["halted"] else []
    return lines + [f"Problem: {p}" for p in result["problems"]]


def _lost(result):
    rows = losses(result["cases"])
    if not rows:
        return "No points were lost.\n" if result["cases"] else "No case was run.\n"
    if result["sealed"]:                                        # the unpublished keys stay unpublished
        return table(("Case", "Tag", "Stage", "Points lost"), [(r["case"], r["tag"], r["stage"], f"{r['points']:.2f}") for r in rows]) + "\n"
    again = "\n".join(f"- `{AGAIN.format(i)}`" for i in dict.fromkeys(r["case"].split("#")[0] for r in rows))
    return table(("Case", "Check", "Stage", "Expected", "Observed", "Points lost"), [(r["case"], f"`{r['id']}` ({r['tag']}): {esc(r['what'], 160)}" + (" *not reached*" if r["state"] == "not_reached" else ""), r["stage"], esc(r["expected"], 160) or "–", esc(r["observed"], 200) or "–", f"{r['points']:.2f}")
                                                                                             for r in rows]) + f"\n\nTo look at one again, first without and then with `--live`:\n\n{again}\n"


def _cases(result):
    out = [table(("Case", "Points", *TAGS, "Calls", "Time"), [(f"{c['id']} {esc(c['title'])}", points(scoring.case(c)), *(points(tuple(100 * x for x in t[k]), 0) if k in (t := scoring.tags(c)) else "" for k in TAGS), c["calls"], f"{c['seconds']:.0f} s") for c in result["cases"]]), "",
           "Columns: " + ", ".join(f"{k} {v.lower()} ({WEIGHTS[k]})" for k, v in TAGS.items()) + ". An empty field: the case doesn't measure it.", ""]
    for c in result["cases"]:
        open_ = [r for r in c["rows"] if r["state"] == "unresolved"]
        if c["blocked"]:
            out.append(f"- {c['id']} ended early at `{c['blocked']['step']}` ({c['blocked']['kind']}): {esc(c['blocked']['why'], 300)}")
        if open_:
            out.append(f"- {c['id']}, open: " + ", ".join(f"`{r['id']}`" for r in open_))
        for g, why in c["gates"].items():
            out.append(f"- {c['id']}, **{esc(checks.GATES[g])}**, broken: {esc('; '.join(why), 300)}")
        if c["defects"] or c["first_verdicts"]:
            out.append(f"- {c['id']}: {len(c['defects'])} verdicts couldn't be used, {len(c['first_verdicts'])} were asked again with all instructions.")
        small = [x["quote"] for v in c["claims"].values() for x in v or () if x["severity"] == "minor"]
        if small and not result["sealed"]:
            out.append(f"- {c['id']}, small unsupported statements that cost nothing: " + "; ".join(esc(x, 160) for x in small))
    return "\n".join([*out, ""])


def _diagnostics(result):
    show = lambda a, b: f"{a} of {b}" if b else "unavailable"  # noqa: E731
    return "\n".join(["## Diagnosis, without points", "", table(("What", "How often"), [(k, show(*v)) for k, v in result["diagnostics"].items()]), ""])


def _repeats(result):
    by = {}
    for c in result["cases"]:
        by.setdefault(c["case"], []).append(c)
    if result["profile"] != "reliability":
        return ""
    rows = []
    for i, found in by.items():
        p, names = [scoring.case(c)[0] for c in found], dict.fromkeys(r["id"] for c in found for r in c["rows"])
        flips = [n for n in names if len({r["score"] for c in found for r in c["rows"] if r["id"] == n}) > 1]
        rows.append((i, len(found), f"{sum(p) / len(p):.2f}", f"{min(p):.2f}–{max(p):.2f}", f"{min(p):.2f}", ", ".join(f"`{n}`" for n in flips) or "none"))
    return "\n".join(["## Repetitions", "", table(("Case", "Runs", "Mean", "Range", "Worst", "Checks that changed"), rows), ""])


def _method(result):
    e, f = result["evaluator"], result["forecast"]
    blind = [b for c in result["cases"] for b in c["blind"]]
    lines = ["## How it was measured", "", f"- Run `{result['run']}`" + (f", judged again from `{result['parent']}`" if result["parent"] else "") + f", started {result['started']}, commit {esc(result['commit'])}.",
             *(f"- {k.capitalize()} agent: {esc(v['model'])}, {v['effort']} effort." for k, v in result["roles"].items()), f"- Evaluator: {esc(e.get('requested_model', '–'))}, {esc(e.get('reasoning', '–'))} effort, rubric {esc(e.get('rubric', '–'))}, {result['review']} material.",
             f"- Forecast: {f['expected']} calls, {f['evaluator_tokens']:,} tokens of the evaluator and {f['app_tokens']:,} of the app's agents, {f['minutes']} minutes. Token limits rest on estimates and can't cap money.",
             "- Calibration: " + ("not made" if not result["calibration"] else f"{result['calibration']['agree'][0]} of {result['calibration']['agree'][1]} examples decided as reviewed") + "."]
    lines += ["- Blind look at an input, without points: " + "; ".join(f"{b['id']}: {b['class'] or b['problem']}, {b['action'] or '–'}" for b in blind) + "."] if blind else []
    a = result["agreement"]
    lines += [f"- Both judgments agree on {a['same']} of {a['of']} checks and on {a['answers'][0]} of {a['answers'][1]} whole answers." + (" Different: " + "; ".join(f"`{esc(i)}` {x} → {y}" for i, x, y in a["differ"]) if a["differ"] else "")] if a else []
    return "\n".join([*lines, "- One run says how one run went. It measures the desktop app through its controller, not its layout, the phone, or whether an experiment does anybody good.", ""])


def render(result, number):
    head = "\n".join(line + "  " for line in map(esc, first(result)))
    return "\n".join([f"# Life Experiments, report {number}", "", f"Profile **{result['profile']}**" + (", unpublished cases" if result["sealed"] else "") + ".", "", head, "", "## Lost points", "", _lost(result), "## Cases", "", _cases(result), _diagnostics(result), _repeats(result), _method(result),
                      "## Data", "", embed(result), ""])


# ---------------------------------------------------------------- files

def reports(folder=REPORTS):
    names = os.listdir(folder) if os.path.isdir(folder) else ()
    return {int(m[1]): os.path.join(folder, n) for n in names if (m := NAME.fullmatch(n))}


def read(path):
    with open(path, encoding="utf-8") as f:
        found = re.findall(r"<!-- audit ([0-9a-f-]{36}) begin -->\n```json\n([^\n`<]*)\n```\n<!-- audit \1 end -->", f.read())
    if len(found) != 1:
        raise ReportError("the report has no complete data")
    r = json.loads(found[0][1])
    if r.get("test") != TEST or r.get("format") != FORMAT or r["run"] != found[0][0]:
        raise ReportError("the data has another format")
    return r


def of_run(run_id, folder=REPORTS):
    return next((r for p in reports(folder).values() if (r := read(p))["run"] == run_id), None)


def publish(result, folder=REPORTS, work=WORK):
    """(number, path). A run that was already published keeps its report."""
    os.makedirs(folder, exist_ok=True)
    with FileLock(os.path.join(work, f"{TEST}.publish.lock"), wait=60):
        found = reports(folder)
        for number, path in found.items():
            if read(path)["run"] == result["run"]:
                return number, path
        number = max(found, default=0) + 1
        path, tmp = os.path.join(folder, f"{TEST}_{number}.md"), os.path.join(folder, f".{uuid.uuid4().hex}.tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(render(result, number))
        os.rename(tmp, path)
        return number, path


def compare(a, b, folder=REPORTS):
    picked = []
    for want in (a, b):
        hit = next(((n, r) for n, p in sorted(reports(folder).items()) if (r := read(p)) and want in (str(n), r["run"])), None)
        if hit is None:
            raise ReportError(f"there is no report for {want}")
        picked.append(hit)
    (n, old), (m, new) = picked
    if changed := [k for k in SAME if old["hashes"][k] != new["hashes"][k]] + [k for k in ("review",) if old[k] != new[k]]:
        return f"Reports {n} and {m} can't be compared: different {', '.join(changed)}."
    x, y = ({c["id"]: c for c in r["cases"] if not c["blocked"]} for r in (old, new))
    lines = [f"Report {n} → {m}: {len({*x} & {*y})} cases in both."]
    for i in (i for i in x if i in y):
        p, q = scoring.case(x[i]), scoring.case(y[i])
        rows = {r["id"]: r["score"] for r in x[i]["rows"]}
        moved = [f"{r['id']} {rows[r['id']]} → {r['score']}" for r in y[i]["rows"] if r["id"] in rows and rows[r["id"]] != r["score"]]
        lines.append(f"  {i}: {points(p)} → {points(q)}" + (f"   {', '.join(moved)}" if moved else ""))
    same = old["profile"] == new["profile"] and old["decision"]["overall"] and new["decision"]["overall"]
    lines.append(f"Overall: {points(old['decision']['overall'])} → {points(new['decision']['overall'])}" if same else "No total: these runs don't have the same complete profile.")
    roles = [k for k in ("main", "sub") if old["roles"] and new["roles"] and old["roles"].get(k) != new["roles"].get(k)]
    under = [f"the {k} agent" for k in roles] + (["the app or the benchmark's code"] if old["hashes"]["app"] != new["hashes"]["app"] else []) + (["the evaluator"] if old["evaluator"].get("invocation_id") != new["evaluator"].get("invocation_id") else [])
    lines += ["Different between them: " + ", ".join(under) + "." + (" With more than one, no difference can be put down to either." if len(under) > 1 else "")] if under else []
    if old["mode"] == "rejudge" or new["mode"] == "rejudge":
        lines.append("A rejudged run compares judgments, not the app.")
    return "\n".join(lines + ["One run of each is a hint, not proof: answers vary from run to run."])
