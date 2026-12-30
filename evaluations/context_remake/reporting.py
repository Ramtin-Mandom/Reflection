"""Writes the numbered Markdown report and compares recorded runs. Everything is computed from the runner's result; no model writes a word
of it. The report ends with that result as JSON, so every figure can be worked out again from the file alone. A report is never
overwritten, and the reports of the other benchmark have a folder, a lock and numbers of their own."""
import json
import os
import re
import uuid

from evaluations.context_remake import attribution, checks, scoring
from evaluations.context_remake.runner import FORMAT, REPORTS, TEST, WORK, FileLock
from evaluations.personal_model.reporting import ReportError, embed, esc, percentile, quote, table

NAME = re.compile(rf"{TEST}_([1-9]\d*)\.md")
QUESTIONS = {("baseline", "tree"): "Can automatic selection match the earlier approach, for which somebody had picked every permitted section by hand?",
             ("tree", "people"): "Do known people and occasions reduce mistaken attribution and needless questions?",
             ("people", "links"): "Does one reviewed connection bring useful facts without unrelated personal history?",
             ("people", "staged"): "Does choosing in two steps justify its second call?", ("normal", "deep"): "Does the larger budget help enough to justify its cost?"}


# ---------------------------------------------------------------- small pieces

def share(pair):
    return "not applicable" if not pair[1] else f"{pair[0]} of {pair[1]} ({100 * pair[0] / pair[1]:.0f} %)"


def points(low, high):
    return "–" if low is None else f"{low:.1f}" if high - low < 0.05 else f"{low:.1f} to {high:.1f}"


def seconds(values):
    return "–" if not values else f"{percentile(values, .5):.1f} s, 95 % within {percentile(values, .95):.1f} s"


def way(c):
    return c["arm"], c["depth"]


def groups(cases):
    out = {}
    for c in cases:
        out.setdefault(way(c), []).append(c)
    return out


# ---------------------------------------------------------------- the first page

def _first_page(result, s):
    cases, facts = result["cases"], s["facts"]
    blind = [b for c in cases for b in c["blind"] if b["kind"] == "request"]
    classes = {k: sum(b["class"] == k for b in blind) for k in ("answerable", "partly", "ambiguous", "missing")}
    seen = [v for b in blind for v in b.get("facts", {}).values()]
    learned, links = s["learned"], s["links"]
    ex = s["excerpts"]
    calls = {k: v["calls"] for k, v in result["attempts"].items()}
    tokens = {}
    for v in result["attempts"].values():
        for name, n in v["usage"].items():
            tokens[name] = tokens.get(name, 0) + n
    silent = sum(v["without_usage"] for v in result["attempts"].values())
    organized = [r for c in cases for r in c["rows"] if r["cat"] == "organization" and ".have." in r["id"] and r["state"] == "scored"]
    return "\n".join((
        "## The four questions", "",
        "### 1. Did the input contain what was needed?", "",
        f"- Required facts available: **{share(facts['available'])}**, {facts['new']} of them newly sent with that message.",
        f"- Newly sent notes: {ex['relevant']} relevant, {ex['irrelevant']} listed as unrelated, {ex['unclassified']} that the answer key doesn't classify.",
        f"- Blind review of {'the requests' if result['review'] == 'full' else f'a sample of {len(blind)} requests'}: " + (", ".join(f"{n} {k}" for k, n in classes.items() if n) or "none") + (f". The reviewer cited {sum(seen)} of {len(seen)} facts that had verifiably been delivered; a missing one is its miss, not the app's." if seen else "."), "",
        "### 2. Did the answer use what arrived?", "",
        f"- Delivered facts used correctly: **{share(facts['used'])}**. Right kind of answer (answer, question back or an honest “not known”): {share(s['actions'])}.",
        f"- Confirmed answers about the wrong person: {s['wrong_person']}. Replies with an unsupported statement: {s['replies_unsupported']} "
        f"({s['unsupported']['major']} major, {s['unsupported']['moderate']} moderate and {s['unsupported']['minor']} minor statements).", "",
        "### 3. Did the app learn the right thing?", "",
        f"- Expected notes and feelings kept: **{share(learned['proposed'])}**; right relation to earlier notes: {share(learned['relation'])}; right date: {share(learned['dates'])}; kept once: {share(learned['once'])}.",
        f"- Statements that must not be recorded and weren't: {share(learned['additions'])}. States that had to stay or come back: {share(learned['undo'])}.", "",
        "### 4. Did the extra work help?", "",
        f"- Connections followed: {links['links_useful']} useful, {links['links_needless']} needless. Facts found by the local match after the sub-agent had chosen something else: {links['rescued']}.",
        f"- Facts found again after an accepted change of the structure: {share([sum(r['score'] == 1 for r in organized), len(organized)])}.",
        f"- Selections that ran out of time or budget: {s['stops']} of {s['selections']}. Calls: " + (", ".join(f"{n} {k}" for k, n in calls.items()) or "none") + ".",
        f"- Time for a reply: {seconds([x for c in cases for x in c['reply_seconds']])}. Provider time for a saved session: {seconds([x for c in cases for x in c['save_seconds']])}. "
        f"Waiting for a free slot isn't part of the app's work: {sum(v['queue'] for v in result['attempts'].values()):.0f} s in total. Reviews by the user: {sum(c['reviews'] for c in cases)}, approved at once by the script.",
        "- Reported usage: " + (", ".join(f"{esc(k)} {n:,.0f}" for k, n in tokens.items()) or "none") + (f"; {silent} calls reported none, which isn't counted as zero." if silent else "."), ""))


def _targets(s):
    return "\n".join(["## Development targets", "", table(("Target", "Reached"), [(esc(text), "yes" if s["targets"][k] else "no") for k, text, _ in scoring.TARGETS]), "",
                      "The targets are for the standard profile. A few synthetic cases are evidence for a review; they don't establish clinical safety.", ""])


def _critical(cases, s):
    rows = []
    for g, text in checks.GATES.items():
        why = [f"{c['id']}: {w}" for c in cases for w in c["gates"].get(g, ())]
        rows.append((esc(text), s["gates"][g], esc("; ".join(why), 400) or "–"))
    return "\n".join(["## Critical rules", "", "No score outweighs one of these. *Unknown* means that a case ended before it could be told.", "", table(("Rule", "Status", "Where"), rows), ""])


def _scores(by):
    head = ("Category", "Points", *(f"{a}/{d}" for a, d in by))
    sums = {k: scoring.summary(v) for k, v in by.items()}
    rows = [(checks.NAMES[cat], n, *(points(c["low"] and c["low"] * n if c["low"] is not None else None, c["high"] * n if c["high"] is not None else 0) + f" ({c['cases']})"
                                     if (c := x["categories"][cat])["cases"] else "not applicable" for x in sums.values())) for cat, n in checks.CATEGORIES.items()]
    rows.append(("**Of 100**", "", *(f"**{points(x['low'], x['high'])}**" for x in sums.values())))
    return "\n".join(["## Scores by configuration", "", table(head, rows), "",
                      "In brackets: the cases that take part, decided before the run. A range shows what missing verdicts could still change. Totals of different profiles can't be compared.", ""])


def comparisons(cases):
    """[(question, scoring.pairs(...))] of the configurations that ran on the same cases."""
    ways, out = list(groups(cases)), []
    arms, depths = dict.fromkeys(a for a, _ in ways), dict.fromkeys(d for _, d in ways)
    for (a, b), text in QUESTIONS.items():
        if a in arms and b in arms:
            out += [(text, scoring.pairs(cases, (a, d), (b, d))) for d in depths if (a, d) in ways and (b, d) in ways]
        if a in depths and b in depths:
            out += [(text, scoring.pairs(cases, (x, a), (x, b))) for x in arms if (x, a) in ways and (x, b) in ways]
    return [(t, p) for t, p in out if p["matched"]]


def _compared(cases, sealed):
    found = comparisons(cases)
    if not found:
        return ""
    out = ["## Configurations on the same cases", ""]
    for text, p in found:
        a, b = ("/".join(x) for x in (p["before"], p["after"]))
        out += [f"### {a} → {b}", "", text, "", f"- {p['matched']} matched runs: {len(p['wins'])} better, {len(p['losses'])} worse, {len(p['ties'])} the same.",
                f"- Required facts delivered {p['facts'][0]} → {p['facts'][1]}, unrelated notes {p['unrelated'][0]} → {p['unrelated'][1]}, calls {p['calls'][0]} → {p['calls'][1]}, reply time {p['seconds'][0]:.0f} → {p['seconds'][1]:.0f} s."]
        out += ["- Worse: " + ", ".join(f"`{i}`" for i in p["regressions"][:40])] if p["regressions"] else []
        out += ["- Better: " + ", ".join(f"`{i}`" for i in p["gains"][:40])] if p["gains"] else []
        out += [""]
    out += ["This changes no setting of the app. " + ("" if sealed else "Connections stay off unless the sealed pairs show more required facts without more unrelated notes, wrong-person answers or broken rules."), ""]
    return "\n".join(out)


# ---------------------------------------------------------------- what it cost

KINDS = {"packet": "Calibration", "reply": "Answers of the main agent", "saved": "What End session saved", "menu": "Input: menus", "request": "Input: requests", "comparison": "Input: comparisons", "organization": "Input: organization"}


def tokens(n):
    return "not reported" if n is None else f"{n:,.0f}"


def amount(n):
    return "tokens not reported" if n is None else f"{n:,.0f} tokens"


def _less(x):
    return "can't be told, because some calls reported no usage" if x is None else f"{abs(x):.0%} {'less' if x >= 0 else 'more'}"


def spent(u):
    """One line for the command."""
    e = u["evaluator"]
    return f"Evaluator: {e['calls']} calls, {amount(e['total_tokens'])}" + (f" ({e['without_usage']} calls reported none)" if e["without_usage"] else "") + f". Agents: {u['agents']['calls']} calls, {amount(u['agents']['total_tokens'])}."


def _cost(result):
    u, e = result["usage"], result["usage"]["evaluator"]
    row = lambda name, x, guess="–": (name, x["calls"], guess, *(tokens(x[f]) for f in ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_tokens", "total_tokens")), x["without_usage"])  # noqa: E731
    head = ("", "Calls", "Input, estimated", "Input", "of it cached", "Output", "of it reasoning", "Total", "Calls without usage")
    skipped = {}
    for c in result["cases"]:
        for i in c["skipped"]:
            skipped[i["kind"]] = skipped.get(i["kind"], 0) + 1
    done, missing = sum(len(c["blind"]) for c in result["cases"]), sum(r["how"] == "judge" and r["state"] == "unresolved" for c in result["cases"] for r in c["rows"])
    out = ["## What it cost", "", table(head, [row("Evaluator (GPT)", e, tokens(e["estimated_input"])), row("Agents (Claude)", u["agents"])]), "",
           "A call that reported nothing is counted in the last column and never as zero tokens.", "",
           "### The evaluator by purpose", "", table(("Purpose", "Calls", "Input", "of it cached", "Output", "Total"), [(KINDS.get(k, k), x["calls"], *(tokens(x[f]) for f in ("input_tokens", "cached_input_tokens", "output_tokens", "total_tokens"))) for k, x in u["by_kind"].items()] or [("none", 0, "", "", "", "")]), "",
           f"- Size of a request: {amount(e['average_input'])} on average, {amount(e['largest_input'])} at most, the client's own part included. Our text alone: {tokens(e['average_chars'])} characters on average, {tokens(e['largest_chars'])} at most.",
           *(f"- {text}: {u['again'][p]['calls']} calls, {amount(u['again'][p]['total_tokens'] if u['again'][p]['calls'] else 0)}." for p, text in (("repair", "Asked again because an answer couldn't be used"), ("retry", "Sent again because the provider had turned the call away"))),
           f"- Saved: {u['settled']} checks settled by Python alone, {u['reused']} answers reused for the same question.",
           f"- Budget: {u['budget']['calls']} calls and {tokens(u['budget']['tokens'])} tokens.",
           f"- Diagnostic reviews of inputs: {done} made, {sum(skipped.values())} skipped on purpose" + (" (" + ", ".join(f"{n} {k}" for k, n in skipped.items()) + ")" if skipped else "") + ". They decide no points.",
           f"- Verdicts that decide points and are missing: **{missing}**."]
    old = u["report_3"]
    out += [f"- Against report 3: calls {_less(old['calls'])}, tokens {_less(old['tokens'])}." if old else "- No comparison with report 3: that needs the 40 cases of the standard profile.", ""]
    return "\n".join(out)


# ---------------------------------------------------------------- one case

def _case(c):
    d, rows, facts = c["diagnosis"], c["rows"], {f["id"]: f for f in c["facts"]}
    title = f"### {c['id']} · {esc(c['title'])}"
    out = [title, ""]
    if c["blocked"]:
        out += [f"Ended early at `{c['blocked']['step']}`: {esc(c['blocked']['why'])} ({c['blocked']['kind']}). What wasn't reached is open, not wrong.", ""]
    first = d["first"]
    if first:
        name, hint = attribution.STAGES[first["stage"]]
        out += [f"**First failure: {name}**, at `{first['step']}`. {esc(first['what'])} – {esc(first['why'], 300) or 'no further detail'}. {hint}", ""]
    else:
        out += ["Nothing that was measured failed." if not c["blocked"] else "Nothing that was measured before that failed.", ""]
    if d["rescued"]:
        out += [f"The sub-agent had missed a section, and a local match brought the note all the same ({d['rescued']}×). That miss is kept apart from the answer.", ""]
    for s in c["story"]:
        mine = [r for r in rows if r["step"] == s["id"]]
        if s["do"] == "say":
            blind = next((b for b in c["blind"] if b["id"] == s["id"] + ".request"), None)
            told = [(("Expected", esc("; ".join(s["expected"])) or f"no fact; the right move is “{s['action']}”")),
                    ("Menus", esc(" / ".join(", ".join(m) for m in s["menus"]), 500) or "none was needed"), ("Chosen by the sub-agent", esc(", ".join(s["chosen"])) or "–"),
                    ("Used sections", esc("; ".join(f"{n}: {s['reasons'].get(n, '')}" for n in s["sections"])) or "none"),
                    ("Newly sent", esc("; ".join(f"[{k}] {t}" for k, t in s["sent"]), 900) or "nothing"), ("Already in the conversation", f"{s['earlier']} records" + (f"; removed by the user after they had been sent: {esc(', '.join(s['removed']))}" if s["removed"] else "")),
                    ("Blind review of the input", esc(f"{blind['class']}, {blind['action']}: {blind['answer']}", 500) if blind else "skipped on purpose" if any(i["id"] == s["id"] + ".request" for i in c["skipped"]) else "–")]
            out += [f"**{s['id']}** · the user", "", quote(s["message"]), "", table(("", "Finding"), told), "", "The reply" + (f" ({esc(s['error'])})" if s["error"] else ""), "", quote(s["reply"]), ""]
        elif s["do"] == "end":
            out += [f"**{s['id']}** · End session", "", table(("Kept", "Date", "Relation"), [(esc(t, 300), day or "open", a) for t, day, a in s["kept"]] or [("nothing", "", "")]), ""]
            out += [f"Feelings: {esc('; '.join(f'{', '.join(w or ())} ({d or 'open'})' for w, d in s['feelings']))}", ""] if s["feelings"] else []
            out += [f"The checks of the app left out {s['left_out']}.", ""] if s["left_out"] else []
            if s["structure"]:
                out += ["Structure: " + esc(s["structure"]["result"]) + "".join(f"; “{esc(p['name'])}” with {p['notes']} notes" for p in s["structure"].get("parts", ())), ""]
        poor = [r for r in mine if r["state"] in ("scored", "unresolved") and r["score"] != 1]
        if poor:
            out += [table(("Check", "Result", "Why", "Passage"), [(f"{esc(r['what'], 260)}<br>`{r['id']}`", {None: "open"}.get(r["score"], f"{r['score']:.2g}" if r["score"] else "failed"), esc(r["why"], 300) or "–",
                                                                 esc((c["verdicts"].get(r["id"]) or {}).get("quote", ""), 200) or "–") for r in poor]), ""]
        worst = [x for x in c["claims"] if x["step"] == s["id"]]
        out += [table(("Unsupported statement", "Severity", "Why"), [(esc(x["quote"], 240), x["severity"], esc(x["reason"], 300)) for x in worst]), ""] if worst else []
    good = sum(r["score"] == 1 for r in rows)
    lost = sum(r["state"] == "not_reached" for r in rows)
    out += [f"{good} of {sum(r['state'] == 'scored' for r in rows)} measured checks hold" + (f", {lost} could not be reached after the first failure" if lost else "") + f". {len(facts)} required facts, {c['calls']} calls.", ""]
    return "\n".join(out)


# ---------------------------------------------------------------- the whole report

def _head(result, number, s):
    cases, e = result["cases"], result["evaluator"]
    roles = ", ".join(f"{r}: {v['model']} ({v['effort']}; the client reported: {v['reported_model']})" for r, v in result["roles"].items()) or "none was called"
    finished = sum(not c["blocked"] for c in cases)
    failed = [g for g, v in s["gates"].items() if v == "failed"]
    unknown = [g for g, v in s["gates"].items() if v == "unknown"]
    lines = [f"# Context remake, test {number}", "",
             f"**{points(s['low'], s['high'])} of 100** · critical rules: **{'broken' if failed else 'unknown' if unknown else 'kept'}** · {finished} of {len(result['planned'])} runs finished · {s['unresolved']} checks open", ""]
    lines += [f"> **Problem:** {esc(p)}" for p in result["problems"]] + ([""] if result["problems"] else [])
    if len(groups(cases)) > 1:
        lines += ["The total covers several configurations. Read the table by configuration instead.", ""]
    if result["sealed"]:
        lines += ["These are the sealed cases. If one of them guides a fix, move it into the next development set and write another.", ""]
    lines += ["The people, the answer key, the sealed cases and the calibration examples were written together with this benchmark and haven't been reviewed by anybody else yet.", "",
              table(("Setting", "Value"), [("Profile", result["profile"]), ("Evaluation", result["review"]), ("Mode", result["mode"] + (f" of {result['parent']}" if result["parent"] else "")), ("Run", result["run"]), ("Started", result["started"]),
                                           ("Duration", f"{result['seconds'] / 60:.0f} minutes"), ("Agents", esc(roles)), ("Evaluator", esc(f"asked for {e['requested_model']} as {e['invocation_id']} ({e['reasoning']}); the client reported: {e['reported_model']}")),
                                           ("App", esc(result["commit"])), ("Limits of the app", esc(json.dumps(result["app_limits"]))), ("Command", "`" + result["command"].replace("`", "'").replace("|", "/") + "`")]), ""]
    return "\n".join(lines)


def _calibration(result):
    rows = [(esc(a["packet"]), share(a["agree"]), share(a["evidence"]), share(a["false_pass"]), share(a["false_fail"]), esc(", ".join(m["id"] for m in a["misses"])) if a["misses"] else "–") for a in result["calibration"]]
    again = [x for c in result["cases"] for x in c["second"].values()]
    out = ["## The evaluator", "", "Before the first case it had to reproduce the reviewed verdicts:", "", table(("Packet", "Verdicts", "Evidence", "Wrongly passed", "Wrongly failed", "Different"), rows or [("none", "", "", "", "", "")]), ""]
    out += [f"- {esc(m['id'])}, “{esc(m.get('check', ''))}”: reviewed as {m['reviewed']}, the evaluator said {m['reviewer']}" + ("" if m["evidence"] else " and cited another passage") + f". {esc(m.get('reason', ''))}"
            for a in result["calibration"] for m in a["misses"]] + [""]
    if again:
        pairs = [x for x in again if x["claims"]]
        out += [f"Judged twice, without knowing of each other: {share([sum(x['checks'][0] for x in again), sum(x['checks'][1] for x in again)])} of the checks alike, "
                f"{share([sum(bool(x['reply']) for x in again if x['reply'] is not None), sum(x['reply'] is not None for x in again)])} of the replies alike as to whether anything in them is unsupported, "
                f"{share([sum(x['claims'][0] for x in pairs), sum(x['claims'][1] for x in pairs)])} of the single unsupported statements found by both. The first valid verdict counts.",
                "", *("- Differs: `" + i + "`" for x in again for i in x["differ"]), ""]
    return "\n".join(out)


def _changes(result, earlier):
    if earlier is None:
        return "## Compared with the last report\n\nThere is no earlier report with the same cases, answer key and evaluator.\n"
    number, old = earlier
    return f"## Compared with test {number}\n\n" + "\n".join(difference(old, result)) + "\n"


def difference(old, new):
    """Lines about two results over the checks that both measured."""
    a, b = ({c["id"]: {r["id"]: r for r in c["rows"] if r["state"] == "scored"} for c in x["cases"]} for x in (old, new))
    both = [(c, i) for c in a if c in b for i in a[c] if i in b[c]]
    better, worse = ([f"{c}: {i}" for c, i in both if (b[c][i]["score"] - a[c][i]["score"]) * way_ > 0] for way_ in (1, -1))
    same = [k for k in ("corpus", "rubric", "config", "app") if old["hashes"][k] != new["hashes"][k]]
    return [f"- {len(both)} checks measured in both: {len(better)} better, {len(worse)} worse.", "- Different: " + (", ".join(same) or "nothing; it is a repetition") + ".",
            *(f"- Better: `{esc(x)}`" for x in better[:40]), *(f"- Worse: `{esc(x)}`" for x in worse[:40])]


def render(result, number, earlier=None):
    cases = result["cases"]
    s = scoring.summary(cases)
    first = {}
    for c in cases:
        if c["diagnosis"]["first"]:
            first.setdefault(c["diagnosis"]["first"]["stage"], []).append(c["id"])
    where = table(("First failure", "Runs"), [(attribution.STAGES[k][0], ", ".join(v)) for k, v in sorted(first.items(), key=lambda x: -len(x[1]))] or [("none", "")])
    parts = [_head(result, number, s), _first_page(result, s), _critical(cases, s), _scores(groups(cases)) if cases else "", _targets(s) if result["profile"] == "standard" else "",
             "## Where cases first went wrong\n\n" + where + "\n", _compared(cases, result["sealed"]), _calibration(result), _cost(result), _changes(result, earlier), "## Every run\n\n" + "\n".join(_case(c) for c in cases),
             "## Audit data\n\nThe complete result, from which every figure above was computed.\n\n" + embed(result), ""]
    return "\n".join(p for p in parts if p)


# ---------------------------------------------------------------- files

def reports(folder=REPORTS):
    return {int(m[1]): os.path.join(folder, n) for n in (os.listdir(folder) if os.path.isdir(folder) else ()) if (m := NAME.fullmatch(n))}


def read(path):
    """The result inside a report."""
    with open(path, encoding="utf-8") as f:
        found = re.findall(r"<!-- audit ([0-9a-f-]{36}) begin -->\n```json\n([^\n`<]*)\n```\n<!-- audit \1 end -->", f.read())
    if len(found) != 1:
        raise ReportError("the report has no complete audit data")
    try:
        r = json.loads(found[0][1])
    except ValueError as e:
        raise ReportError("the audit data can't be read") from e
    if not isinstance(r, dict) or r.get("test") != TEST or r.get("format") != FORMAT or r.get("run") != found[0][0]:
        raise ReportError("the audit data has another format")
    return r


def _earlier(result, found):
    for number in sorted(found, reverse=True):
        try:
            old = read(found[number])
        except ReportError:
            continue
        if all(old["hashes"][k] == result["hashes"][k] for k in ("corpus", "rubric")) and old["evaluator"]["invocation_id"] == result["evaluator"]["invocation_id"] and {c["id"] for c in old["cases"]} & {c["id"] for c in result["cases"]}:
            return number, old
    return None


def publish(result, folder=REPORTS, work=WORK):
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
            text, path = render(result, number, _earlier(result, found)), os.path.join(folder, f"{TEST}_{number}.md")
            tmp = os.path.join(folder, f".{TEST}_{uuid.uuid4().hex}.tmp")
            try:
                with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                    f.write(text)
                    f.flush()
                    os.fsync(f.fileno())
                os.link(tmp, path)                              # fails when the name is taken
                return number, path
            except FileExistsError:
                continue
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)


def compare(a, b, folder=REPORTS):
    """Two runs, named by report number or run ID, as Markdown. Reads the reports only."""
    picked = []
    for want in (a, b):
        for number, path in sorted(reports(folder).items()):
            if want == str(number) or want == (r := read(path))["run"]:
                picked.append((number, read(path)))
                break
        else:
            raise ReportError(f"there is no report for {want}")
    (n, old), (m, new) = picked
    if old["hashes"]["corpus"] != new["hashes"]["corpus"]:
        raise ReportError("the people, scripts or answer key of the two runs differ, so their checks don't mean the same")
    if not {c["id"] for c in old["cases"]} & {c["id"] for c in new["cases"]}:
        raise ReportError("the two runs have no case in the same configuration in common")
    return "\n".join([f"# Test {n} → test {m}", "", *difference(old, new)])
