"""The evaluator's client without what a coding agent needs and a reviewer doesn't.

Codex puts about 58,000 characters in front of every request: how to work on code, tools, permissions, skills, how to lead other
agents, and the AGENTS.md of the folder it runs in, which is this app's own. That was about 11,800 of the 12,400 tokens of a small
review, and it told the evaluator things about the app that it isn't supposed to know. Here the reviewer's instructions take the
place of the built-in ones, and the rest is turned off where the client has a setting for it. Model, reasoning, sandbox, sign-in and
provider stay as they were, and so does the app's own adapter.

    python -m evaluations.context_remake.lean        measures both ways with `codex debug prompt-input`. No model is called.
"""
import copy
import hashlib
import json
import os
import shutil
import subprocess
import tempfile

from app import providers

# In the configuration reference of Codex: project_doc_max_bytes, skills.include_instructions, agents.enabled, model_instructions_file.
# The two include_ settings aren't in it; client 0.177.4 follows them. An unknown setting is ignored and only costs its tokens.
SETTINGS = ("project_doc_max_bytes=0", "skills.include_instructions=false", "agents.enabled=false", "include_permissions_instructions=false", "include_environment_context=false")
OFF = ("goals", "view_image", "sleep_tool")
# `incremental_tools` stays on: turning it off only moves the tools to a field that `prompt-input` doesn't show.


def options(instructions):
    out = [x for s in (f'model_instructions_file="{instructions.replace(os.sep, "/")}"', *SETTINGS) for x in ("-c", s)]
    return out + [x for f in OFF for x in ("--disable", f)]


class _With:
    """A runner that adds options to a request, in front of the "-" that stands for the standard input."""

    def __init__(self, inner, extra):
        self.inner, self.extra = inner, extra

    def run(self, args, *rest, **kw):
        return self.inner.run([*args[:-1], *self.extra, args[-1]], *rest, **kw)


class LeanCodex(providers.CodexAdapter):
    def send(self, *, system=None, **kw):
        if not system:
            return super().send(system=system, **kw)
        folder = self.schema_dir or os.path.join(tempfile.gettempdir(), "reflection-review")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"instructions-{hashlib.sha256(system.encode()).hexdigest()[:12]}.md")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(system)
        twin = copy.copy(self)
        twin.runner = _With(self.runner, options(path))
        return providers.CodexAdapter.send(twin, system=None, **kw)


def overhead(model, lean, exe=None, cwd=None):
    """{part: characters} of what the client adds to a request, from its own offline preview. It runs with an empty home of its own, so
    neither the sign-in nor the user's settings are read."""
    exe = exe or providers.find_codex()
    with tempfile.TemporaryDirectory() as home:
        cache, short = os.path.join(os.path.expanduser("~"), ".codex", "models_cache.json"), os.path.join(home, "short.md")
        if os.path.exists(cache):
            shutil.copy(cache, home)                            # which instructions and tools belong to the model
        with open(short, "w", encoding="utf-8") as f:
            f.write("-")
        args = [exe, "debug", "prompt-input", "-c", f'model="{model}"', "-c", 'web_search="disabled"', *(x for f in providers.CODEX_OFF for x in ("--disable", f)), *(options(short) if lean else ()), "-"]
        done = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=90, cwd=cwd or home, env={**os.environ, "CODEX_HOME": home})
    try:
        rows = json.loads(done.stdout)
    except ValueError:
        raise RuntimeError(f"the client has no preview of its requests: {done.stderr.strip()[-300:]}") from None
    out = {}
    for m in rows:
        if m.get("tools"):
            out["tools"] = out.get("tools", 0) + len(json.dumps(m, ensure_ascii=False))
        for c in m.get("content") or ():
            text = c.get("text", "")
            if text != "-":
                name = text.lstrip("<# ").split("\n")[0].split(">")[0][:40]
                out[name] = out.get(name, 0) + len(text)
    return out


def main(say=print):
    from evaluations.context_remake import runner, usage
    setup = runner.load_config("standard")["evaluator"]
    for lean in (False, True):
        parts = overhead(setup["invocation_id"], lean, cwd=os.path.dirname(os.path.abspath(__file__)))
        total = sum(parts.values())
        say(f"{'Lean' if lean else 'Standard'} client: {total:,} characters in front of every request, about {total / usage.CLIENT_CHARS:,.0f} tokens")
        for name, n in sorted(parts.items(), key=lambda x: -x[1]):
            say(f"  {n:>7,}  {name}")


if __name__ == "__main__":
    main()
