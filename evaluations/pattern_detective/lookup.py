"""How long the local pattern lookup takes with 100, 1,000 and 10,000 patterns.

    .venv\\Scripts\\python -m evaluations.pattern_detective.lookup [--sizes 100 1000 10000] [--rounds 200]

Everything lives in a temporary folder. Each store has patterns with 1 to 12 notes, cue words that many patterns share, exclusions, closed
sections and a third of expired cards. "cold" is the first lookup on a new connection (the disk cache of the system stays warm), "warm" the later ones.
"disabled" is the check a chat makes when patterns are off. The size of what a model would read is counted too; how good a real
model's findings are is not measured here.
"""
import argparse
import random
import statistics
import tempfile
import time
from datetime import timedelta
from pathlib import Path

from app import clock, db, eligible, ledger
from app import pattern_repo as repo
from app.contexts_repo import create_context

TARGET_MS = 20
WHERE = ("plan", "exam", "garden", "team", "music", "letter", "budget", "kitchen", "course", "report")
WHAT = ("delayed", "skipped", "rushed", "shared", "practised", "repeated", "postponed", "rested", "argued", "finished")


def words(n):
    """A made-up word per number, so that most patterns have some words of their own and share others."""
    return "".join("bcdfghjklm"[int(d)] + "aeiou"[int(d) % 5] for d in f"{n:04d}")


def seed(path, size, rng):
    conn = db.connect(path)
    db.init_schema(conn)
    contexts = [create_context(conn, f"Section {n}") for n in range(40)]
    today = clock.today()
    with conn:
        conn.executemany("INSERT INTO context_nodes(context_id, use) VALUES(?, 'auto')", [(c,) for c in contexts])
        for n in range(size):
            own, home = words(n), contexts[n % len(contexts)]
            day = (today - timedelta(days=rng.randrange(5, 60) if n % 3 else rng.randrange(150, 900))).isoformat()
            cases = []
            for k in range(rng.randrange(1, 13)):
                oid, now = db.new_id(), db.utc_now()
                conn.execute("INSERT INTO personal_observations(id, text, event_date, precision, origin, status, recorded_utc, updated_utc) VALUES(?,?,?,'day','user_statement','confirmed',?,?)",
                             (oid, f"I {WHAT[n % 10]} the {WHERE[n // 10 % 10]} for {own} again, time {k}.", day, now, now))
                conn.execute("INSERT INTO observation_contexts(observation_id, context_id) VALUES(?,?)", (oid, home))
                if k % 5 == 4:
                    conn.execute("INSERT INTO observation_contexts(observation_id, context_id) VALUES(?,?)", (oid, contexts[(n + 7) % len(contexts)]))
                cases.append(repo.case(oid, [oid], "yes", [repo.impact("wellbeing", "harmful", 2, "tired", sources=[oid])], date=day))
            groups = [[f"the {WHERE[n // 10 % 10]} {own}" if n % 4 else f"the {WHERE[n // 10 % 10]}"], [WHAT[n % 10]]]
            pid = repo.create(conn, repo.blank(f"The {WHERE[n // 10 % 10]} {own}", f"Before the {own} the user has {WHAT[n % 10]} the {WHERE[n // 10 % 10]}", contexts=[home], cases=cases,
                                               cues={"groups": groups, "exclude": ["holiday"]}), "active", "agree", importance=n % 5)
            repo.publish(conn, pid, today=today if n % 3 else today - timedelta(days=900))
    conn.execute("ANALYZE")
    conn.close()
    return contexts


def messages(size, contexts, rng, rounds):
    out = []
    for i in range(rounds):
        n = rng.randrange(size)
        text = (f"I {WHAT[n % 10]} the {WHERE[n // 10 % 10]} {words(n)} today.", f"I {WHAT[n % 10]} the {WHERE[n // 10 % 10]} and I am tired.",
                "The server is down and I can't log in.", f"What about my pattern with the {WHERE[n // 10 % 10]} {words(n)}?")[i % 4]
        out.append((text, [contexts[(n + k) % len(contexts)] for k in range(3)]))
    return out


def p95(values):
    return sorted(values)[max(0, int(len(values) * 0.95) - 1)]


def measure(size, rounds, folder):
    rng, path = random.Random(size), str(Path(folder) / f"{size}.db")
    began = time.perf_counter()
    contexts = seed(path, size, rng)
    seeded, todo = time.perf_counter() - began, messages(size, contexts, rng, rounds)
    closed = [contexts[7]]
    cold, warm, found, tokens = [], [], 0, []
    for text, here in todo[:20]:
        conn = db.connect(path)
        elig = eligible.resolve(conn, (), closed)
        began = time.perf_counter()
        repo.lookup(conn, text, here, elig)
        cold.append((time.perf_counter() - began) * 1000)
        conn.close()
    conn = db.connect(path)
    elig, allowed = eligible.resolve(conn, (), closed), set()
    for text, here in todo:
        began = time.perf_counter()
        cards = repo.lookup(conn, text, here, elig)
        warm.append((time.perf_counter() - began) * 1000)
        found += bool(cards)
        tokens += [c.tokens for c in cards]
        allowed |= {c.id for c in cards}
    leaks = conn.execute(f"SELECT COUNT(*) FROM pattern_dependencies d JOIN observation_contexts c ON c.observation_id = d.source_id WHERE c.context_id = ? AND d.card_id IN "
                         f"({','.join('?' * len(allowed))})", (closed[0], *allowed)).fetchone()[0]
    off = []
    for _ in range(rounds):
        began = time.perf_counter()
        conn.execute("SELECT value FROM prefs WHERE key = 'pattern_chat'").fetchone()
        off.append((time.perf_counter() - began) * 1000)
    # one correction withdraws what rests on it, whatever the size of the collection
    oid = conn.execute("SELECT observation_id FROM pattern_evidence LIMIT 1").fetchone()[0]
    began = time.perf_counter()
    with conn:
        conn.execute("UPDATE personal_observations SET text = 'Corrected.', version = version + 1 WHERE id = ?", (oid,))
        ledger.source_changed(conn, oid)
    withdrawn = (time.perf_counter() - began) * 1000
    conn.close()
    return {"size": size, "cold": cold, "warm": warm, "off": off, "found": found, "rounds": rounds, "tokens": max(tokens, default=0), "leaks": leaks, "withdraw": withdrawn, "seeded": seeded,
            "mb": Path(path).stat().st_size / 1e6}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sizes", nargs="+", type=int, default=[100, 1000, 10000])
    ap.add_argument("--rounds", type=int, default=200)
    a = ap.parse_args()
    print("patterns | cold median / p95 | warm median / p95 | disabled p95 | with a card | largest card | from a closed section | one correction | store | seeding")
    ok = True
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        for size in a.sizes:
            r = measure(size, a.rounds, folder)
            ok &= p95(r["warm"]) < TARGET_MS and not r["leaks"]
            print(f"{size:>8} | {statistics.median(r['cold']):.2f} / {p95(r['cold']):.2f} ms | {statistics.median(r['warm']):.2f} / {p95(r['warm']):.2f} ms | {p95(r['off']):.3f} ms | "
                  f"{r['found']} of {r['rounds']} | {r['tokens']} tokens | {r['leaks']} | {r['withdraw']:.1f} ms | {r['mb']:.0f} MB | {r['seeded']:.0f} s", flush=True)
    print(f"Target: warm p95 under {TARGET_MS} ms and nothing from a closed section: {'met' if ok else 'NOT met'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
