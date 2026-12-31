"""Remote providers for remote-assisted chat, reached only through their installed command-line clients.

Each adapter receives the approved request text on standard input and nothing else: it runs in an
empty working folder owned by the app, with the client's tools, plugins, MCP servers and user settings
turned off, so the model has no way to open Reflection's database, files, credentials or Schedule
Maxing. One provider conversation is kept per Reflection session: the first send creates it and every
later send or retry resumes that same conversation. A replacement is never created silently.

Two roles use these adapters (`app/agents.py`): the main agent keeps one conversation per session, and the
sub-agent gets a new one-shot conversation with no tools for every helper job. The model and its reasoning
effort are separate choices; `efforts` lists what the model supports, and the installed Codex client's own model
list narrows it further.

A yapping turn (`web_search=True`, `schema=None`) is plain conversation: the only tool it gets is the
provider's own web search (Claude Code's WebSearch, Codex's live web search), and the answer is plain text.

Verified on 2026-12-06 against official docs and the installed clients (Claude Code 2.1.334,
codex-cli 0.174.0-alpha.17), including a synthetic canary-file test and a resume test for each model.
"""
import glob
import hashlib
import json
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass

from app.cancel import Cancelled

CLAUDE_HANDLING = ("Sent with your Claude login through Claude Code. Claude Code keeps the conversation as a "
                   "plaintext transcript on this computer (in your user folder under .claude\\projects) for 30 "
                   "days by default so it can be resumed. Anthropic's retention depends on your account: for "
                   "consumer plans 30 days, or up to 5 years if you allow your chats to be used for training.")
CODEX_HANDLING = ("Sent with your ChatGPT login through the Codex app's command-line client. Codex keeps the "
                  "conversation on this computer so it can be resumed. OpenAI's documentation does not state how "
                  "long Codex conversations are kept or whether they are used for training when you sign in "
                  "with ChatGPT; check your ChatGPT data controls.")


CLAUDE_SESSION_ONLY = ("Session only controls what Reflection stores. Claude Code still keeps its own transcript of the "
                       "conversation on this computer for 30 days, and Anthropic keeps it per your account.")
CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    label: str
    vendor: str
    client: str             # "claude" or "codex"
    model: str
    efforts: tuple          # the levels the model supports, by the provider's own names, lowest first
    session_only_ok: bool   # remote use allowed for session-only chats (documented handling)
    handling: str
    session_only_note: str
    default_effort: str = "medium"


SPECS = (
    ProviderSpec("claude-opus-5-5", "Claude Opus 5.5", "Anthropic", "claude", "claude-opus-5-5", CLAUDE_EFFORTS,
                 True, CLAUDE_HANDLING, CLAUDE_SESSION_ONLY),
    ProviderSpec("claude-sonnet-5-5", "Claude Sonnet 5.5", "Anthropic", "claude", "claude-sonnet-5-5",
                 CLAUDE_EFFORTS, True, CLAUDE_HANDLING, CLAUDE_SESSION_ONLY),
    ProviderSpec("codex-gpt-6.2-sol", "Codex GPT-6.2 Sol", "OpenAI", "codex", "gpt-6.2-sol",
                 ("low", "medium", "high", "xhigh", "max", "ultra"), False, CODEX_HANDLING,
                 "Not available for session-only chats: how long Codex keeps conversations is not documented."),
)

# Requested models with no verified adapter. They are shown as unavailable and can't be chosen.
CANDIDATES = (("Codex Astra", "Not available yet: Reflection has no tested connection for this model."),)


def spec(provider_id):
    return next((s for s in SPECS if s.id == provider_id), None)


def describe(provider_spec, effort=None):
    """The model with its effort, e.g. "Claude Opus 5.5 · medium effort"."""
    noun = "effort" if provider_spec.client == "claude" else "reasoning"
    return f"{provider_spec.label} · {effort or provider_spec.default_effort} {noun}"


@dataclass(frozen=True)
class Availability:
    ok: bool
    reason: str = ""
    version: str = ""
    efforts: tuple = ()     # the levels the installed client reports; empty when it reports none


def supported_efforts(provider_spec, availability=None):
    listed = availability.efforts if availability else ()
    return tuple(e for e in provider_spec.efforts if e in listed) if listed else provider_spec.efforts


CALL, CONVERSATION = "call", "conversation"


@dataclass(frozen=True)
class CallMeta:
    """What was asked for and what the client reported about one call. Numbers and names only, never content. None and
    () mean "not reported", which is not the same as zero.

    `input_tokens` counts all input, cached parts included. `output_tokens` includes `reasoning_tokens`. `usage_scope`
    and `cost_scope`: `call`, or `conversation` when the figure can include earlier calls of a resumed conversation;
    such figures must not be added up. `cost_estimate_usd` is the client's own estimate from list prices, not a bill."""
    requested_model: str
    requested_effort: str
    reported_models: tuple = ()
    reported_effort: str | None = None
    input_tokens: int | None = None
    cached_input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None
    total_tokens: int | None = None
    duration_ms: int | None = None
    cost_estimate_usd: float | None = None
    usage_scope: str = ""
    cost_scope: str = ""

    @property
    def identity(self):
        """"confirmed", "mismatch", or "not reported": a requested model is never taken for a confirmed one."""
        if not self.reported_models:
            return "not reported"
        return "confirmed" if self.requested_model in self.reported_models else "mismatch"


def _number(source, key, kind=int):
    """A count or amount a client reported, or None when it is missing or not a plain number."""
    value = source.get(key) if isinstance(source, dict) else None
    ok = isinstance(value, (int, float) if kind is float else int) and not isinstance(value, bool) and value >= 0
    return value if ok else None


def _sum(*values):
    return None if None in values else sum(values)


def _claude_meta(result, model, effort, create):
    """From the JSON answer of `claude -p`. `usage` covers this call, and its input leaves out what came from or went to
    the cache. `modelUsage` and `total_cost_usd` cover the whole conversation when it was resumed."""
    usage = result.get("usage")
    models = result.get("modelUsage") if isinstance(result.get("modelUsage"), dict) else {}
    read, output = _number(usage, "cache_read_input_tokens"), _number(usage, "output_tokens")
    told = _sum(_number(usage, "input_tokens"), read, _number(usage, "cache_creation_input_tokens"))
    cost = _number(result, "total_cost_usd", float)
    return CallMeta(model, effort, tuple(models), None, told, read, output,
                    _number(models.get(model), "thinkingTokens") if create else None, _sum(told, output),
                    _number(result, "duration_ms"), cost, CALL if usage else "",
                    "" if cost is None else CALL if create else CONVERSATION)


def _codex_meta(events, model, effort, create):
    """From the events of `codex exec --json`, which name neither the model nor the effort that served the call. Its
    input includes the cached part. The client counts from the conversation's running totals, so for a resumed
    conversation the figures can include earlier turns."""
    usage = next((e.get("usage") for e in reversed(events) if e.get("type") == "turn.completed"), None)
    told, output = _number(usage, "input_tokens"), _number(usage, "output_tokens")
    return CallMeta(model, effort, (), None, told, _number(usage, "cached_input_tokens"), output,
                    _number(usage, "reasoning_output_tokens"), _sum(told, output),
                    usage_scope=("" if not usage else CALL if create else CONVERSATION))


@dataclass(frozen=True)
class RemoteResult:
    data: dict
    conversation_id: str
    meta: CallMeta | None = None


class ProviderError(Exception):
    """`code`: unavailable, continuation (cannot resume), exists (ID already used), unknown (it may have been
    received), model_mismatch, malformed, tool_use, failed. `meta`: what the client still reported about the call. `timed_out`: it was
    stopped because its time was over. The code says whether it may have been received, which is another matter."""

    def __init__(self, code, message="", meta=None, timed_out=False):
        super().__init__(message or code)
        self.code, self.meta, self.timed_out = code, meta, timed_out


class RunTimeout(Exception):
    pass


# ---------------------------------------------------------------- running a client

class _ProcessHandle:
    """Lets the app's CancelToken stop a client: cancel() closes the 'connection', here the process."""

    def __init__(self, proc):
        self.proc = proc

    def close(self):
        try:
            self.proc.kill()
        except OSError:
            pass


class SubprocessRunner:
    def run(self, args, stdin_text, cwd, token, timeout, on_line=None, env_overrides=None):
        """Runs a client with the request on stdin. Returns (exit code, stdout, stderr).
        Raises Cancelled when stopped and RunTimeout when it takes too long."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("REFLECTION_")}
        env.update(env_overrides or {})
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                cwd=cwd, env=env, text=True, encoding="utf-8", errors="replace", creationflags=flags)
        handle = _ProcessHandle(proc)
        token.attach(handle)
        timed_out = threading.Event()
        timer = threading.Timer(timeout, lambda: (timed_out.set(), _ProcessHandle(proc).close()))
        timer.start()
        err_parts = []
        err_thread = threading.Thread(target=lambda: err_parts.append(proc.stderr.read()), daemon=True)
        err_thread.start()
        out_parts = []
        try:
            try:
                proc.stdin.write(stdin_text)
                proc.stdin.close()
            except OSError:
                pass
            for line in proc.stdout:
                out_parts.append(line)
                if on_line:
                    on_line(line.rstrip("\n"))
            proc.wait()
            err_thread.join(5)
        finally:
            timer.cancel()
            token.detach(handle)
        if token.cancelled:
            raise Cancelled()
        if timed_out.is_set():
            raise RunTimeout()
        return proc.returncode, "".join(out_parts), "".join(err_parts)


def find_claude():
    found = shutil.which("claude")
    if found:
        return found
    candidate = os.path.join(os.path.expanduser("~"), ".local", "bin", "claude.exe")
    return candidate if os.path.isfile(candidate) else None


def find_codex():
    found = shutil.which("codex")
    if found:
        return found
    base = os.environ.get("LOCALAPPDATA", "")
    hits = sorted(glob.glob(os.path.join(base, "OpenAI", "Codex", "bin", "*", "codex.exe")), key=os.path.getmtime)
    return hits[-1] if hits else None


def codex_efforts(cache_path, model):
    """The reasoning levels the installed Codex client's own model list gives for a model: (levels, why not)."""
    try:
        with open(cache_path, encoding="utf-8") as f:
            models = json.load(f).get("models", [])
    except (OSError, ValueError):
        return (), "Codex's model list was not found. Open the Codex app once to refresh it."
    m = next((x for x in models if isinstance(x, dict) and x.get("slug") == model), None)
    if m is None:
        return (), f"The installed Codex client does not offer {model}."
    levels = tuple(lvl["effort"] for lvl in m.get("supported_reasoning_levels", [])
                   if isinstance(lvl, dict) and isinstance(lvl.get("effort"), str))
    return levels, "" if levels else f"The installed Codex client lists no reasoning levels for {model}."


def codex_model_supported(cache_path, model, effort):
    """Checks the installed Codex client's own model list for this model and effort."""
    levels, why = codex_efforts(cache_path, model)
    if why:
        return False, why
    if effort not in levels:
        return False, f"{model} does not support {effort} reasoning in the installed Codex client."
    return True, ""


def _version(runner, exe, cwd):
    from app.cancel import CancelToken
    code, out, err = runner.run([exe, "--version"], "", cwd, CancelToken(), 20)
    if code != 0:
        raise ProviderError("unavailable", (err or out).strip()[:200])
    return out.strip().splitlines()[0] if out.strip() else ""


# ---------------------------------------------------------------- adapters

# Claude Code's own system prompt is for coding; a yapping turn, which has no app header, gets this instead.
CLAUDE_PLAIN_SYSTEM = "You are Claude, talking with the user."


class ClaudeAdapter:
    def __init__(self, provider_spec, runner=None, exe="auto"):
        self.spec = provider_spec
        self.runner = runner or SubprocessRunner()
        self.exe = find_claude() if exe == "auto" else exe

    def check(self):
        if not self.exe:
            return Availability(False, "Claude Code is not installed (the claude command was not found).")
        try:
            return Availability(True, "", _version(self.runner, self.exe, os.path.expanduser("~")))
        except (ProviderError, OSError, RunTimeout, Cancelled) as e:
            return Availability(False, f"Claude Code did not start: {e}")

    def send(self, *, conversation_id, create, prompt, system, schema, cwd, token, timeout=300,
             on_conversation=None, web_search=False, effort=None, temporary=False):
        s = self.spec
        tools = ["--tools", "WebSearch", "--allowedTools", "WebSearch"] if web_search else ["--tools", ""]
        args = [self.exe, "-p", "--model", s.model, "--effort", effort or s.default_effort, *tools, "--strict-mcp-config",
                "--mcp-config", '{"mcpServers":{}}', "--setting-sources", "", "--disable-slash-commands",
                "--output-format", "json", "--system-prompt", system or CLAUDE_PLAIN_SYSTEM]
        if schema is not None:
            args += ["--json-schema", json.dumps(schema)]
        if temporary:
            if not create or web_search:
                raise ValueError("Temporary requests require a fresh conversation without search.")
            args += ["--no-session-persistence"]
        else:
            args += ["--session-id", conversation_id] if create else ["--resume", conversation_id]
        try:
            env = {"env_overrides": {"CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1"}} if temporary else {}
            code, out, err = self.runner.run(args, prompt, cwd, token, timeout, **env)
        except RunTimeout:
            raise ProviderError("unknown", "Claude did not answer in time; it may have received the message", timed_out=True)
        except OSError as e:
            raise ProviderError("unavailable", f"Claude Code could not be started: {e}") from e
        text = f"{out}\n{err}"
        if "No conversation found" in text:
            raise ProviderError("continuation", "Claude could not find this session's conversation")
        if "already in use" in text:
            raise ProviderError("exists", "this session's Claude conversation already exists")
        try:
            result = json.loads(out)
        except ValueError:
            if code != 0:
                raise ProviderError("failed", (err or out).strip()[:300] or "Claude Code failed")
            raise ProviderError("malformed", "Claude Code returned an unreadable answer")
        if not isinstance(result, dict):
            raise ProviderError("malformed", "Claude Code returned an unreadable answer")
        meta = _claude_meta(result, s.model, effort or s.default_effort, create)
        if result.get("is_error") or code != 0:
            raise ProviderError("failed", str(result.get("result") or err or "Claude Code failed")[:300], meta)
        if meta.identity != "confirmed":
            raise ProviderError("model_mismatch", f"Claude answered with {', '.join(meta.reported_models) or 'an unknown model'}",
                                meta)
        if not temporary and result.get("session_id") not in (None, conversation_id):
            raise ProviderError("continuation", "Claude answered in a different conversation")
        if schema is None:
            text = result.get("result")
            if not isinstance(text, str) or not text.strip():
                raise ProviderError("malformed", "Claude returned an empty answer", meta)
            return RemoteResult({"answer": text}, conversation_id, meta)
        data = result.get("structured_output")
        if not isinstance(data, dict):
            raise ProviderError("malformed", "Claude did not return the structured reply", meta)
        return RemoteResult(data, conversation_id, meta)


CODEX_OFF = ("shell_tool", "apps", "plugins", "browser_use", "browser_use_external", "computer_use",
             "in_app_browser", "image_generation", "hooks", "multi_agent", "memories")
CODEX_ALLOWED_ITEMS = {"agent_message", "reasoning"}
CODEX_HARMLESS_MCP = {("codex", "list_mcp_resources"), ("codex", "list_mcp_resource_templates")}


class CodexAdapter:
    def __init__(self, provider_spec, runner=None, exe="auto", schema_dir=None, cache_path=None):
        self.spec = provider_spec
        self.runner = runner or SubprocessRunner()
        self.exe = find_codex() if exe == "auto" else exe
        self.schema_dir = schema_dir
        self.cache_path = cache_path or os.path.join(os.path.expanduser("~"), ".codex", "models_cache.json")

    def check(self):
        if not self.exe:
            return Availability(False, "The Codex app's command-line client was not found.")
        levels, why = codex_efforts(self.cache_path, self.spec.model)
        if why:
            return Availability(False, why)
        try:
            return Availability(True, "", _version(self.runner, self.exe, os.path.expanduser("~")), levels)
        except (ProviderError, OSError, RunTimeout, Cancelled) as e:
            return Availability(False, f"Codex did not start: {e}")

    def _schema_file(self, schema):
        folder = self.schema_dir or os.path.join(os.environ.get("TEMP", "."), "reflection-schema")
        os.makedirs(folder, exist_ok=True)
        text = json.dumps(schema)
        # One file per schema: a helper job and a reply never overwrite each other's.
        path = os.path.join(folder, f"schema-{hashlib.sha256(text.encode()).hexdigest()[:12]}.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def send(self, *, conversation_id, create, prompt, system, schema, cwd, token, timeout=300,
             on_conversation=None, web_search=False, effort=None, temporary=False):
        s = self.spec
        search = "live" if web_search else "disabled"
        common = ["--json", "-m", s.model, "-c", f'model_reasoning_effort="{effort or s.default_effort}"', "-c", f'web_search="{search}"']
        for feature in CODEX_OFF:
            common += ["--disable", feature]
        common += ["--skip-git-repo-check", "--ignore-user-config", "--ignore-rules"]
        if temporary:
            if not create or web_search:
                raise ValueError("Temporary requests require a fresh conversation without search.")
            common += ["--ephemeral", "-c", 'history.persistence="none"']
        if schema is not None:
            common += ["--output-schema", self._schema_file(schema)]
        if create:
            args = [self.exe, "exec"] + common + ["--sandbox", "read-only", "-C", cwd, "-"]
        else:
            args = [self.exe, "exec", "resume", conversation_id] + common + ["-"]
        state = {"thread": None}

        def on_line(line):
            try:
                event = json.loads(line)
            except ValueError:
                return
            if event.get("type") == "thread.started" and not state["thread"]:
                state["thread"] = event.get("thread_id")
                if create and on_conversation and state["thread"]:
                    on_conversation(state["thread"])

        # Codex has no separate system prompt: the app-owned header, if any, leads every request.
        stdin = f"{system}\n\n{prompt}" if system else prompt
        try:
            code, out, err = self.runner.run(args, stdin, cwd, token, timeout, on_line=on_line)
        except RunTimeout:
            if state["thread"] or not create:
                raise ProviderError("unknown", "Codex did not answer in time; it may have received the message", timed_out=True)
            raise ProviderError("failed", "Codex did not start the conversation in time", timed_out=True)
        except OSError as e:
            raise ProviderError("unavailable", f"Codex could not be started: {e}") from e
        events = []
        for line in out.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                events.append(event)
        meta = _codex_meta(events, s.model, effort or s.default_effort, create)
        thread = next((e.get("thread_id") for e in events if e.get("type") == "thread.started"), None)
        if not create and thread and thread != conversation_id:
            raise ProviderError("continuation", "Codex answered in a different conversation")
        for e in events:
            if e.get("type") in ("turn.failed", "error"):
                msg = (e.get("error") or {}).get("message") if isinstance(e.get("error"), dict) else e.get("message")
                if not create and "not found" in str(msg).lower():
                    raise ProviderError("continuation", "Codex could not find this session's conversation")
                raise ProviderError("failed", str(msg or "Codex failed")[:300], meta)
        items = [e["item"] for e in events if e.get("type") == "item.completed" and isinstance(e.get("item"), dict)]
        for it in items:
            kind = it.get("type")
            if kind in CODEX_ALLOWED_ITEMS or (web_search and kind == "web_search"):
                continue
            if kind == "mcp_tool_call" and (it.get("server"), it.get("tool")) in CODEX_HARMLESS_MCP:
                continue
            raise ProviderError("tool_use", f"Codex tried to use a tool ({kind}); the answer was not used", meta)
        if code != 0:
            raise ProviderError("failed", (err or "Codex failed").strip()[:300])
        messages = [it.get("text", "") for it in items if it.get("type") == "agent_message"]
        if schema is None:
            if not messages or not messages[-1].strip():
                raise ProviderError("malformed", "Codex returned an empty answer", meta)
            return RemoteResult({"answer": messages[-1]}, thread or conversation_id, meta)
        try:
            data = json.loads(messages[-1])
        except (IndexError, ValueError):
            raise ProviderError("malformed", "Codex did not return the structured reply", meta)
        if not isinstance(data, dict):
            raise ProviderError("malformed", "Codex did not return the structured reply", meta)
        return RemoteResult(data, thread or conversation_id, meta)


def adapter_for(provider_id, runner=None):
    s = spec(provider_id)
    if s is None:
        raise ProviderError("unavailable", f"unknown provider {provider_id!r}")
    return (ClaudeAdapter if s.client == "claude" else CodexAdapter)(s, runner=runner)
