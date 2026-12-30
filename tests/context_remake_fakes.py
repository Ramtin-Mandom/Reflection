"""A complete run of the Context remake benchmark with stand-ins for all three models, in a temporary folder."""
from evaluations.context_remake import __main__ as cli
from evaluations.context_remake import corpus, runner, standins

SETUP = f'capacity_confirmed = true\n[roles.main]\nprovider = "{standins.MAIN}"\neffort = "high"\n[roles.sub]\nprovider = "{standins.SUB}"\neffort = "low"\n'


class Bench:
    """`faults`: as in `standins.Actor`. `change`: what the evaluator gets wrong."""

    def __init__(self, tmp_path, monkeypatch, faults=None, change=None):
        self.root, self.faults, self.lines, self.driven = tmp_path, faults or {}, [], []
        self.c = corpus.load()
        self.judge = standins.Evaluator(self.c.anchors, change)
        (tmp_path / "live.toml").write_text(SETUP, encoding="utf-8")
        drive, tap, bench = runner.Run._drive, runner.driver.Tap, self

        def driven(run, x, name):
            case, wire = run.c.cases[x["case"]], {}
            actor = standins.Actor(run.c.people[case["person"]], case, run.c.keys[x["case"]], x["arm"], bench.faults)
            actor.step = lambda: wire["now"].step
            clients = actor.clients()

            class Tap(tap):
                def __init__(self, *args, **kw):
                    super().__init__(*args, **kw)
                    wire["now"] = self
            monkeypatch.setattr(runner.driver, "Tap", Tap)
            run.client = lambda spec, folder: clients[spec.id]
            bench.driven.append(x["id"])
            return drive(run, x, name)
        monkeypatch.setattr(runner.Run, "_drive", driven)

    def __call__(self, *argv, live=True, **kw):
        """The exit code; what was printed is in `lines`."""
        self.lines = []
        bound = {"requested_model": "Stand-in", "invocation_id": "stand-in", "reasoning": "medium", "problem": ""}
        return cli.main([*(["--live"] if live else []), *argv], reports=str(self.root / "reports"), work=str(self.root), say=self.lines.append,
                        client=lambda spec, folder: Ready(), bind=lambda setup: (self.judge, dict(bound)), **kw)

    @property
    def run_id(self):
        return next(x.split()[-1] for x in self.lines if x.startswith("Run "))

    def ledger(self, run_id=None):
        return runner.Ledger(str(self.root), run_id or self.run_id)

    def reports(self):
        return sorted((self.root / "reports").glob("**/*.md"))


class Ready:
    def check(self):
        return next(iter(standins.SETUP["status"].values()))
