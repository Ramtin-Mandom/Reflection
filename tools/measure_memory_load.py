"""How fast the Personal Memory Index and a whole request are with a growing record. Made-up notes only; nothing is sent.

    .venv\\Scripts\\python tools\\measure_memory_load.py [--out result.json] [--sizes 100 1000 5000 10000] [--old]

`--old` measures the same work with the way notes were chosen before version 2.1 (a short section whole, no ranking by the question).

Each size gets a fresh temporary profile in a process of its own. Two run at the same time. The benchmark's people aren't used.
"""
import argparse
import json
import random
import subprocess
import sys
import tempfile
import time
import tracemalloc
from datetime import date, timedelta

from _common import ROOT  # noqa: F401 - also makes the app and the tests importable

SECTIONS = ("Work", "Family", "Study", "Health", "Friends", "Money", "Garden", "Music")
TARGET = {1000: 50, 10000: 150}                              # milliseconds at 95 %
QUERIES, MESSAGES = 300, 60
FACTS = (("projector", "Oskar"), ("caravan", "Wilma"), ("microscope", "Henk"), ("rowing boat", "Pia"), ("sewing machine", "Ulf"), ("ladder", "Greta"),
         ("greenhouse", "Ivo"), ("accordion", "Selma"))


class World:
    """A profile with `n` notes: 4,000 invented words, some far more common than others, and 400 names."""

    def __init__(self, n, folder, switches=None):
        from app import personal_repo
        from app.domain import Feeling
        from evaluations.personal_model import contracts, harness
        self.rng = random.Random(4)
        self.words = ["".join(self.rng.choice("bcdfglmnprstv") + self.rng.choice("aeiou") for _ in range(self.rng.randint(2, 4))) for _ in range(4000)]
        self.weights, self.names = [1 / (i + 3) for i in range(4000)], [w.capitalize() for w in self.words[-400:]]
        clients = {contracts.MAIN: contracts.Client(contracts.MAIN), contracts.SUB: contracts.Client(contracts.SUB)}
        self.main, self.sub = clients[contracts.MAIN], clients[contracts.SUB]
        self.driver = harness.Driver(folder, harness.Wire("load", clients), {**contracts.SETUP, "switches": switches or {}}, deadline=600)
        self.ctl = self.driver.open()
        self.ctl.set_settings(feeling=Feeling.READY)
        self.sections = [self.ctl.create_context(s, f"{s} matters.", select=True) for s in SECTIONS]
        self.notes, today = [], date(2026, 12, 15)
        with self.ctl.store:
            for i in range(n):
                day = (today - timedelta(days=self.rng.randint(0, 2500))).isoformat()
                self.notes.append(personal_repo.insert_observation(self.ctl.store, [self.sections[i % 8]], self.text(), day))
            self.facts = []                                  # (question, the note it needs, a note that supports it), one per section
            for i, (thing, person) in enumerate(FACTS):
                note = lambda text, back: personal_repo.insert_observation(self.ctl.store, [self.sections[i]], text, (today - timedelta(days=back)).isoformat())  # noqa: E731,B023
                self.facts.append((f"What did {person} and I agree about the {thing}?", note(f"{person} and I agreed to share the {thing} every second week.", 700 + i),
                                   note(f"{person} brought the {thing} back too late.", 400 + i)))

    def text(self, words=15):
        found = self.rng.choices(self.words, self.weights, k=words)
        return f"I talked with {self.rng.choice(self.names)} about the {' '.join(found)}."


def timed(fn):
    began = time.perf_counter()
    out = fn()
    return out, (time.perf_counter() - began) * 1000


def spread(values):
    values = sorted(values)
    return {"median": round(values[len(values) // 2], 3), "p95": round(values[max(0, -(-len(values) * 95 // 100) - 1)], 3), "largest": round(values[-1], 3)}


def references_ms():
    """Following ten references to eight sections, by label and by name, in milliseconds."""
    from app import references
    catalog = {f"C{i}": {"type": "context", "id": str(i), "name": s} for i, s in enumerate(SECTIONS, 1)}
    out = {}
    for how, given in (("labels", list(catalog)), ("names", [s.upper() for s in SECTIONS])):
        given = [*given, *given[:2]]
        out[how] = spread([timed(lambda: references.resolve_all(given, catalog, "context", names=True))[1] for _ in range(500)])  # noqa: B023
    return out


def one(n, old=False):
    from app import continuity, personal_repo, recall
    from app.domain import Feeling
    from app.memory_index import MemoryIndex
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        w = World(n, folder, {"rank_notes": False, "lean_on_topic": False} if old else None)
        ctl, conn, out = w.ctl, w.ctl.store, {"notes": n}
        out["build_ms"] = round(sorted(timed(MemoryIndex(conn).refresh)[1] for _ in range(3))[1], 1)
        tracemalloc.start()
        index = MemoryIndex(conn)
        index.refresh()
        out["memory_mb"] = round(tracemalloc.get_traced_memory()[0] / 1e6, 1)
        tracemalloc.stop()

        def changed(write):                                  # (the index afterwards, the time it took to catch up)
            write()
            count, ms = timed(index.refresh)
            return count, ms
        adds = [changed(lambda i=i: w.notes.append(personal_repo.add_observation(conn, [w.sections[i % 8]], f"Quokka number {i}. " + w.text(), "2026-12-14"))) for i in range(20)]
        fixes = [changed(lambda i=i: ctl.correct_observation(w.notes[i], text=f"Corrected with Zyzzyva. {w.text()}")) for i in range(20)]
        gone = w.notes[20:40]
        drops = [changed(lambda i=i: ctl.delete_observation(i)) for i in gone]
        for name, rows in (("add", adds), ("correct", fixes), ("delete", drops)):
            out[f"{name}_ms"], out[f"{name}_sources"] = spread([ms for _, ms in rows]), max(c for c, _ in rows)
        out["idle_ms"] = spread([timed(index.refresh)[1] for _ in range(100)])
        fresh = MemoryIndex(conn)
        fresh.refresh()
        out["same_as_rebuilt"] = fresh.records == index.records and not set(gone) & set(index.records)
        out["finds_corrected"] = len(index.search("What about Zyzzyva?", w.sections).matches) == 20

        asked = [f"What did {w.rng.choice(w.names)} say about the {' '.join(w.rng.choices(w.words, w.weights, k=6))}?" for _ in range(QUERIES)]
        queries = []
        conn.set_trace_callback(queries.append)
        index.search(asked[0], w.sections)
        out["queries_search"] = len(queries)
        queries.clear()
        conn.set_trace_callback(None)
        out["search_ms"] = spread([timed(lambda q=q: index.search(q, w.sections))[1] for q in asked])
        out["search_one_section_ms"] = spread([timed(lambda q=q: index.search(q, w.sections[:1]))[1] for q in asked])
        out["continuity_ms"] = spread([timed(lambda: continuity.load(conn, w.sections, None, ctl.continuity_limits))[1] for _ in range(50)])

        trace, build, search, tried, tokens, writes = [], [], [], [], [], len(w.main.calls)
        w.sub.answers["tagging"] = lambda prompt: {"tags": ["C1"]}
        for i in range(MESSAGES):                            # ordinary messages, with everything around them
            seen = w.driver.say(asked[i] if i % 3 else "What have I tried before that helped?")
            build.append(seen["build_ms"])
            (search if i % 3 else tried).append(seen["routing"]["search_ms"])      # the question looks through every note once more
            tokens.append(sum(r["tokens"] for r in seen["ranking"] if r["sent"]))
            trace.append(len(seen["calls"]))
        out.update(request_ms=spread(build), search_in_request_ms=spread(search), search_what_helped_ms=spread(tried), note_tokens=spread(tokens), calls_per_message=max(trace),
                   main_calls=len(w.main.calls) - writes)
        # Eight questions, each about one old note. A new conversation for each, so nothing was sent before.
        select, spent, notes, sizes, queries = recall.select, [], [], [], []
        got = {"needed_notes": 0, "supporting_notes": 0, "notes_twice": 0}

        def watched(*a, **kw):
            rows, ms = timed(lambda: select(*a, **kw))
            spent.append(ms)
            return rows
        recall.select = watched
        for i, (question, need, support) in enumerate(w.facts):
            ctl.end_session()
            ctl.close_without_summary(ctl.current.id)
            ctl.new_session("saved")
            ctl.set_settings(feeling=Feeling.READY)
            for s in w.sections:
                ctl.select_context(s)
            w.sub.answers["tagging"] = lambda prompt, name=SECTIONS[i]: {"tags": [k for k, v in json.loads(prompt)["allowed_tags"].items() if v == name]}
            made = []
            conn.set_trace_callback(made.append)
            seen = w.driver.say(question)
            conn.set_trace_callback(None)
            queries.append(sum(q.lstrip()[:6].upper() == "SELECT" for q in made))
            rows = [r for r in seen["ranking"] if r["sent"]]
            ids = [r["id"] for r in rows]
            here = {*ids, *(d.split(":")[1].split("@")[0] for d in seen["delivered"] if d.startswith("entry:"))}
            notes.append(len(ids))
            sizes.append(sum(r["tokens"] for r in rows))
            got["needed_notes"] += need in here
            got["supporting_notes"] += support in here
            got["notes_twice"] += len(ids) - len(set(ids))
        recall.select = select
        out.update(got, notes_per_question=spread(notes), tokens_per_question=spread(sizes), choosing_ms=spread(spent), reads_per_message=max(queries))
        out.update({f"references_{k}_ms": v for k, v in references_ms().items()})
        w.driver.close()
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--sizes", type=int, nargs="+", default=[100, 1000, 5000, 10000])
    p.add_argument("--out")
    p.add_argument("--old", action="store_true", help="choose notes as before version 2.1")
    p.add_argument("--one", type=int, help=argparse.SUPPRESS)
    a = p.parse_args()
    if a.one is not None:
        print(json.dumps(one(a.one, a.old)))
        return
    rows, running, left = {}, [], sorted(a.sizes, reverse=True)
    while left or running:
        while left and len(running) < 2:
            n = left.pop(0)
            running.append((n, subprocess.Popen([sys.executable, __file__, "--one", str(n), *(["--old"] if a.old else [])], stdout=subprocess.PIPE, text=True)))
        n, job = running.pop(0)
        text = job.communicate()[0]
        if job.returncode:
            sys.exit(f"{n} notes failed")
        rows[n] = json.loads(text.splitlines()[-1])
    found = [rows[n] for n in sorted(rows)]
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(found, f, indent=1)
    for key in found[0]:
        show = lambda v: f"{v['median']} / {v['p95']}" if isinstance(v, dict) else v  # noqa: E731
        print(f"{key:24}" + "".join(f"{show(r[key])!s:>20}" for r in found))
    for r in found:
        if r["notes"] in TARGET:
            for key in ("search_ms", "search_in_request_ms", "search_what_helped_ms"):
                good = r[key]["p95"] < TARGET[r["notes"]]
                print(f"{r['notes']} notes, {key}: {'under' if good else 'NOT under'} {TARGET[r['notes']]} ms at 95 %")


if __name__ == "__main__":
    main()
