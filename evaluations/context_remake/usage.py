"""What the evaluator costs: an estimate before a call, a budget that stops a run in time, and the figures of the report.

The estimate was fitted to the 271 first requests of report 3: what the client adds, and one token for four characters of ours. It was never more than 3 % off.
A call that reported no usage keeps saying so. The budget counts it with its estimate, the report never as zero.
"""
import threading

from evaluations.personal_model.harness import BudgetExhausted

CLIENT_CHARS, CHARS = 4.95, 4.0                                 # characters per token: the client's own text, and ours
OVERHEAD = {"standard": 11800, "lean": 2500}                    # tokens the client puts in front of a request
ANSWER = {"review": 220, "judge": 520}                          # tokens of a usual answer, reasoning included
TYPICAL = {False: {"review": 1240, "judge": 2200}, True: {"review": 810, "judge": 3160}, "packet": 1770}    # tokens of our own text, efficient and full, as `--replay 3` measured them
FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_tokens", "total_tokens")
REPORT_3 = {"report": 3, "calls": 411, "without_usage": 37, "repairs": 101, "input_tokens": 4880254, "cached_input_tokens": 2222848, "output_tokens": 109869, "reasoning_tokens": 17680,
            "total_tokens": 4990123, "runs": 40}                # kept here, because Git ignores the reports


def estimate(chars, client="lean"):
    return round(OVERHEAD[client] + chars / CHARS)


class Budget:
    """Calls and tokens the evaluator may still use. `take` before a call reserves what it will probably need, `settle` corrects it."""

    def __init__(self, calls=None, tokens=None, spent=()):
        self.calls, self.tokens, self._lock = calls, tokens, threading.Lock()
        self.used_calls, self.used_tokens = len(spent), sum(map(counted, spent))

    def room(self, calls=1, tokens=0):
        return (self.calls is None or self.used_calls + calls <= self.calls) and (self.tokens is None or self.used_tokens + tokens <= self.tokens)

    def take(self, tokens):
        with self._lock:
            if not self.room(1, tokens):
                raise BudgetExhausted()
            self.used_calls, self.used_tokens = self.used_calls + 1, self.used_tokens + tokens

    def settle(self, reserved, rows):
        with self._lock:
            self.used_calls += len(rows) - 1
            self.used_tokens += sum(map(counted, rows)) - reserved


def counted(row):
    """Tokens of a call for the budget: what was reported, else what was expected of it."""
    n = (row.get("usage") or {}).get("total_tokens")
    return row["reserve"] if n is None else n


def _add(rows):
    """Sums over calls. A field nobody reported is None and not 0."""
    out = {"calls": len(rows), "failed": sum(r["outcome"] != "answered" for r in rows), "without_usage": sum(not _told(r) for r in rows)}
    for f in FIELDS:
        n = [r["usage"][f] for r in rows if r.get("usage") and r["usage"].get(f) is not None]
        out[f] = sum(n) if n else None
    return out


def _told(r):
    return bool(r.get("usage")) and r["usage"].get("total_tokens") is not None


def summary(rows, agents, budget, planned, reused=0, settled=0):
    """`rows`: the evaluator's calls: {"kind", "part", "chars", "estimate", "reserve", "outcome", "usage"}. `agents`: the same of the app's own agents."""
    told = [r for r in rows if _told(r)]
    sizes, n = [r["usage"]["input_tokens"] for r in told if r["usage"].get("input_tokens") is not None], len(rows)
    total = _add(rows)
    return {"evaluator": {**total, "estimated_input": sum(r["estimate"] for r in rows), "estimated_input_of_reported": sum(r["estimate"] for r in told),
                          "average_input": round(sum(sizes) / len(sizes)) if sizes else None, "largest_input": max(sizes, default=None),
                          "average_chars": round(sum(r["chars"] for r in rows) / n) if n else None, "largest_chars": max((r["chars"] for r in rows), default=None)},
            "agents": _add(agents), "by_kind": {k: _add([r for r in rows if r["kind"] == k]) for k in dict.fromkeys(r["kind"] for r in rows)},
            "again": {p: _add([r for r in rows if r["part"] == p]) for p in ("repair", "retry")}, "reused": reused, "settled": settled, "budget": budget,
            "report_3": _against(total) if planned == REPORT_3["runs"] else None}


def _against(total):
    """Savings against report 3, or None for tokens as long as some call didn't report its own."""
    whole = total["total_tokens"] is not None and total["without_usage"] <= total["failed"]
    return {"calls": 1 - total["calls"] / REPORT_3["calls"], "tokens": 1 - total["total_tokens"] / REPORT_3["total_tokens"] if whole else None}
