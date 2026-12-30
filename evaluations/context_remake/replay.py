"""Puts a recorded run through the evaluation once more, with the verdicts it got then. Nothing is called and nothing is written.

It answers what a change of the evaluator's requests could have broken without anyone noticing: whether every check is still asked, whether
the passages on which the earlier verdicts rest are still in the material, whether the same verdicts lead to the same points and the
same first failures, and what the requests would cost. It can't say whether the evaluator would decide the same: that takes a live run.
"""
import json
import re
import tempfile

from evaluations.context_remake import attribution, checks, material, reporting, review, runner, scoring, usage
from evaluations.personal_model import harness
from evaluations.personal_model.judge import locate

from app import providers


class Recorded:
    """An evaluator that gives the verdicts of the recorded run, in today's answer format."""

    def __init__(self, verdicts, claims):
        self.spec = providers.ProviderSpec(review.EVALUATOR, "Recorded", "Nobody", "codex", "recorded", ("medium",), False, "", "", "medium")
        self.verdicts, self.claims, self.sizes = verdicts, claims, []

    def send(self, *, prompt, system, schema, **kw):
        r = json.loads(prompt)
        self.sizes.append(len(prompt) + len(system))
        _fits(r, schema)
        rows = []
        for q in r["checks"]:
            v = self.verdicts[q["assess"], json.dumps(q["in"])]
            about = [q["in"]] if isinstance(q["in"], str) else q["in"]
            absent = v["verdict"] == "fail" and not any(_found(v["quote"], r["texts"][a]) for a in about)
            rows.append({"check": q["check"], "verdict": v["verdict"], "quote": "" if absent else _today(v["quote"], [r["texts"][a] for a in about]), "evidence": [], "reason": v["reason"], "severity": v["severity"]})
        return providers.RemoteResult({**({"verdicts": rows} if rows else {}), **({"unsupported": [{k: c[k] for k in ("quote", "reason", "severity")} for c in self.claims or ()]} if r.get("reply") else {})}, "recorded")


def _fits(r, schema):
    row = schema["properties"].get("verdicts", {}).get("items", {}).get("properties", {})
    if row and (row["check"]["enum"] != [q["check"] for q in r["checks"]] or set(row["evidence"]["items"]["properties"]["id"]["enum"]) != set(r["texts"])):
        raise AssertionError("the answer format doesn't name the labels of the request")


def _plain(text):
    """Without what the format of the material adds to a note: references, the line about its date and place, and labels."""
    text = re.sub(r" · #[0-9a-f]{7}", "", text)
    text = re.sub(r"\n\((?:event date: |date: |no date|\d{4}-)[^\n]*", "", text)
    return " ".join(re.sub(r"^(?:Note|Summary|As it was before): ", "", text, flags=re.M).split())


def _about(quote):
    """The line under a note as it was written before c3, "(2026-02; filed in: X)", in today's words; "" for any other passage."""
    m = re.fullmatch(r"\(?(?:(\d{4}[-\d]*)|no date, written down (\d{4}-\d\d-\d\d))(?:; [^\n]*)?", quote)
    return "" if not m else f"event date: {m[1]};" if m[1] else f"event date: not known; recorded: {m[2]}"


def _found(quote, text):
    if not quote or locate(quote, text) is not None or _plain(quote) in _plain(text):
        return True
    if _about(quote):
        return _about(quote) in text
    # a passage over several lines, whose parts stand in different places today
    lines = [_plain(re.sub(r"\(?date: ", "", x.replace("date: open", "no date"))).split(" · ")[0] for x in quote.split("\n")]
    return all(x in _plain(text) or x in text for x in lines)


def _today(quote, texts):
    """The recorded passage as it reads in today's text: the longest line of it that is there."""
    if any(locate(quote, t) for t in texts) or not quote:
        return quote
    if _about(quote):
        return _about(quote)
    return next((x for x in sorted(re.split(r"\n| \(date: ", quote), key=len, reverse=True) for y in (x, re.sub(r"^(?:Note|Summary): | · #[0-9a-f]{7}", "", x)) if any(locate(y, t) for t in texts)), quote)


def look(run_id, work=runner.WORK, full=False, folder=runner.corpus.HERE, report=None):
    """{"asked", "lost", "evidence", "gone", "wrong_settled", "python", "rows", "stages", "points", "sizes", "items", ...}. `report`: the published result."""
    ledger = runner.Ledger(work, run_id)
    plan = ledger.plan()
    c = runner.corpus.load(folder, holdout=plan["sealed"])
    if plan["hashes"]["corpus"] != c.digest:
        raise runner.ConfigError("the people, scripts or answer key changed since that run")
    old_rows = {x["id"]: {r["id"]: r for r in x["rows"]} for x in report["cases"]} if report else {}
    old_first = {x["id"]: (x["diagnosis"]["first"] or {}).get("stage") for x in report["cases"]} if report else {}
    out = {"asked": 0, "lost": [], "evidence": 0, "gone": [], "settled": 0, "wrong_settled": [], "python": 0, "changed": [], "stages": [], "defects": [], "sizes": [], "failures": 0, "claims": 0, "calls": 0, "inputs": 0, "looks": []}
    cases, cfg = [], {**plan["config"], "full": full, "inspect": [], "diagnostics": runner.load_config("standard", setup_path="none")["diagnostics"]}
    for x in plan["planned"]:
        seen = ledger.load("case:" + x["id"])
        if seen is None or not seen["steps"]:
            continue
        case = c.cases[x["case"]]
        read = lambda v=None, n=None: checks.Reader(c.people[case["person"]], case, c.keys[x["case"]], seen, v, n).run()  # noqa: E731, B023
        reader, verdicts, claims, asked = read(), {}, {}, set()
        for i in review.inputs(seen):
            chosen = runner.looked_at(cfg, plan["planned"], x, i["id"])
            out["inputs"] += not chosen
            if chosen:
                out["looks"].append(len(review.INPUT) + len(json.dumps({"kind": i["kind"], "texts": i["texts"]}, ensure_ascii=False, separators=(",", ":"))))
        for item in material.outputs(seen, reader, full):
            then = ledger.load(f"output:{x['id']}:{item['id']}")
            if not then:
                continue
            texts = item["artifacts"]
            asked |= {q["id"] for q in item["checks"]} | set(item["settled"])
            out["settled"] += len(item["settled"])
            out["wrong_settled"] += [k for k, v in item["settled"].items() if then["verdicts"].get(k, v)["verdict"] != v["verdict"]]
            passages = [(k, q) for k, v in then["verdicts"].items() for q in (v["quote"], *(e["quote"] for e in v["evidence"]))] + [("unsupported", n["quote"]) for n in then["claims"] or ()]
            for k, quote in passages:
                out["evidence"] += 1
                if not any(_found(quote, t) for t in [*texts.values(), "\n".join(texts.values())]):
                    out["gone"].append((f"{x['case']}.{item['id']}" if k == "unsupported" else k, quote))
            missing = [q for q in item["checks"] if q["id"] not in then["verdicts"]]
            send = {**item, "checks": [q for q in item["checks"] if q not in missing]}
            speaker = Recorded({(q["check"], json.dumps(q["among"][0] if len(q["among"]) == 1 else q["among"])): then["verdicts"][q["id"]] for q in send["checks"]}, then["claims"])
            with tempfile.TemporaryDirectory() as tmp:
                wire = harness.Wire("replay", {review.EVALUATOR: speaker}, None, purposes=review.PURPOSES)
                now = review.Reviewer(wire, tmp, "medium").grade(send)
            out["calls"] += len(speaker.sizes)
            out["sizes"] += speaker.sizes
            out["defects"] += [f"{k}: {w}" for k, w in now["defects"].items()]
            verdicts.update(now["verdicts"])
            out["failures"] += sum(v["verdict"] in ("fail", "partial") for v in now["verdicts"].values())
            if now["claims"] is not None:
                claims[item["id"]] = now["claims"]
                out["claims"] += len(now["claims"])
        out["asked"] += len(asked)
        out["lost"] += [q["id"] for q in reader.asked if q["id"] not in asked]
        again = read(verdicts, claims)
        before = old_rows.get(x["id"], {})
        out["python"] += sum(r["how"] == "python" for r in again.rows)
        for r in again.rows if before else ():
            if (was := before.get(r["id"])) is None or (was["state"], was["score"]) != (r["state"], r["score"]):
                out["changed"].append(r["id"])
        out["lost"] += [i for i in before if i not in {r["id"] for r in again.rows}]
        found = attribution.diagnose(again)
        if before and (found["first"] or {}).get("stage") != old_first[x["id"]]:
            out["stages"].append(x["id"])
        cases.append({**x, "rows": again.rows, "declared": checks.declared(case, c.keys[x["case"]], x["arm"], x["depth"]), "gate_status": again.gate_status, "blocked": seen["blocked"]})
    out["points"], out["runs"] = scoring.total(scoring.categories(cases))[:2], len(cases)
    out["packets"] = [len(review.OUTPUT) + len(json.dumps(review._question(p["texts"], {q["id"]: q for q in review.packet_item(p)["checks"]}, []), ensure_ascii=False, separators=(",", ":"))) for p in c.anchors]
    return out


def projected(found, client="lean"):
    """(calls, tokens, the largest request) of the evaluator if the recorded run were judged now, without repairs."""
    size = lambda chars: usage.estimate(chars, client)  # noqa: E731
    graded, looks = [*found["packets"], *found["sizes"]], found["looks"]
    return len(graded) + len(looks), sum(size(n) + usage.ANSWER["judge"] for n in graded) + sum(size(n) + usage.ANSWER["review"] for n in looks), max(map(size, [*graded, *looks]))


def main(run_id, work=runner.WORK, reports=reporting.REPORTS, say=print, full=False, folder=runner.corpus.HERE):
    published = next((r for p in reporting.reports(reports).values() if (r := reporting.read(p))["run"] == run_id), None)
    if run_id.isdigit():                                        # the number of a report
        path = reporting.reports(reports).get(int(run_id))
        published = reporting.read(path) if path else None
        run_id = published["run"] if published else run_id
    f = look(run_id, work, full, folder, published)
    lost = lambda name: f"{len(f[name])}" + (": " + ", ".join(str(x) for x in f[name][:8]) if f[name] else "")  # noqa: E731
    say(f"{f['runs']} recorded cases, {'full' if full else 'efficient'} evaluation. Nothing was called.")
    say(f"Checks for the evaluator: {f['asked']}, of them {f['settled']} settled by Python. Not covered any more: {lost('lost')}.")
    say(f"Settled differently from the evaluator then: {lost('wrong_settled')}.")
    say(f"Passages the earlier verdicts rest on: {f['evidence']}. No longer in the material: {lost('gone')}.")
    say(f"Checks by Python alone: {f['python']}. Rows with another result than in the report: {lost('changed') if published else 'no report to compare with'}.")
    say(f"Failed verdicts {f['failures']} and unsupported statements {f['claims']} came through. Unreadable: {lost('defects')}. Cases with another first failure: {lost('stages')}.")
    say(f"Points: {reporting.points(*f['points'])}. Reviews of inputs skipped on purpose: {f['inputs']}.")
    for client in usage.OVERHEAD:
        calls, tokens, largest = projected(f, client)
        say(f"Evaluator with the {client} client: {calls} calls, about {tokens:,} tokens, the largest request about {largest:,}. Report 3 used {usage.REPORT_3['calls']} calls and {usage.REPORT_3['total_tokens']:,} tokens.")
    return int(any(f[k] for k in ("lost", "wrong_settled", "gone", "changed", "stages", "defects")))


