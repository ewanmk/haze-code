"""Claude on the user's own plan (Pro, Max and up), through Anthropic's own Claude Code program.

A plan token only works with Claude Code, so Haze Code never calls Anthropic with it. It starts the official `claude`
program with that program's own tools, settings and memory switched off, and lends it Haze Code's tools over the pipe
the Claude Agent SDK also uses. Claude's tool calls come back to the normal agent loop, so permissions, undo and the
context rules work as with any other model.

One process lives for one request: it waits while Haze Code runs the tools, and ends with Claude's last reply. Claude
Code keeps a copy of the conversation in HAZE_HOME/claude, and the next request picks that copy up again. If the
history was changed in between (rewound, shortened, begun with another model), Claude is told the changed part as text.
"""
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from . import config, tools

HOME = config.HOME / "claude"
_FILE = HOME / "threads.json"
KEEP = 30                       # saved conversations per session: enough to rewind a good way back
PREFIX = "mcp__haze__"          # what Claude Code puts in front of the names of tools it was lent
MISSING = ("Claude Code isn't installed on this PC, and a Claude token only works with it. "
           "To install it, open PowerShell, paste this line and press Enter:\nirm https://claude.ai/install.ps1 | iex\n"
           "Then try again here. You don't have to open Claude Code or sign in to it. The Claude desktop app isn't enough.")
WHOLE = 108                     # characters in a plan token. Only used to explain a refused one, never to refuse it
_lock = threading.RLock()
_waiting: dict[str, list] = {}  # session -> processes that wait for the results of tool calls


class ClaudeError(RuntimeError):
    pass


# --- the program ----------------------------------------------------------------

def program() -> str:
    """The real claude.exe. npm's claude.cmd would send everything through cmd.exe, which garbles quotes."""
    found = shutil.which("claude.exe") or shutil.which("claude")
    places = [Path(found)] if found else []
    if found:
        places.insert(0, Path(found).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe")
    # where its installers put it: a program that was already open, like this one, doesn't see a changed PATH
    places += [Path.home() / ".local" / "bin" / "claude.exe",
               Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "claude.exe",
               Path(os.environ.get("APPDATA", "")) / "npm" / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"]
    exe = next((p for p in places if p.suffix.lower() == ".exe" and p.is_file()), None)
    if not exe:
        raise ClaudeError(MISSING)
    return str(exe)


def command() -> list[str]:
    return [program()]


def environment(token: str = "") -> dict:
    """Without any other Claude or Anthropic setting: an API key would win over the token, and cost money."""
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("ANTHROPIC", "CLAUDE")) or k.upper() == "CLAUDE_CODE_GIT_BASH_PATH"}
    env.update({
        "CLAUDE_CONFIG_DIR": str(HOME / "config"),           # apart from the user's own Claude Code
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "CLAUDE_CODE_DISABLE_NONSTREAMING_FALLBACK": "1", "CLAUDE_CODE_MAX_RETRIES": "4",
        "DISABLE_AUTO_COMPACT": "1",                         # Haze Code looks after the context
        "ENABLE_TOOL_SEARCH": "false", "MAX_MCP_OUTPUT_TOKENS": "60000",
        "CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT": "0",            # a tool may wait for the user's approval
    })
    if token:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = token
    return env


def make_token() -> None:
    """Open a terminal with `claude setup-token`. It stays open, because the token is shown only once. It is wide, because
    Claude Code before 2.1.352 broke the token in two in a narrow one, and then half of it is easily left behind."""
    exe = program().replace("'", "''")
    subprocess.Popen(["conhost.exe", "powershell", "-NoLogo", "-NoProfile", "-NoExit", "-Command",
                      f"mode con: cols=150 lines=40; & '{exe}' setup-token"], env=environment(),
                     cwd=Path.home(), creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))


def clean_token(text: str) -> str:
    text = re.sub(r"\s+", "", text)                          # a terminal breaks the long line when it's copied
    if text.startswith("sk-ant-api"):
        raise ClaudeError("That's an API key, not a plan token. Choose Anthropic as the service for it.")
    token = re.search(r"sk-ant-oat[\w-]+", text)             # without quotes, or a "CLAUDE_CODE_OAUTH_TOKEN=" in front
    if text and not token:
        raise ClaudeError("That isn't a Claude token. It's a long line that starts with sk-ant-oat.")
    return token[0] if token else ""


class Run:
    """One claude process."""

    def __init__(self, token, model, system, schemas=None, *, effort=None, thinking=True, resume=None, cwd=None, save=False):
        self.inbox, self.outbox, self.results, self.calls = queue.Queue(), queue.Queue(), {}, {}
        self.lock, self.models, self.sid, self.errors = threading.Lock(), [], None, ""
        self.mark, self.asked = "", set()                     # where the conversation is, and the tool calls it waits for
        self.started = False
        self.tools = [{"name": x["function"]["name"], "description": x["function"]["description"],
                       "inputSchema": x["function"]["parameters"]} for x in schemas or []]
        HOME.mkdir(parents=True, exist_ok=True)
        self.prompt = HOME / f"prompt-{uuid.uuid4().hex[:8]}.txt"          # too long for a command line
        self.prompt.write_text(system or "You are a helpful assistant.", encoding="utf-8")
        args = [*command(), "-p", "--output-format", "stream-json", "--input-format", "stream-json", "--verbose",
                "--include-partial-messages", "--tools", "", "--strict-mcp-config", "--setting-sources", "",
                "--disable-slash-commands", "--system-prompt-file", str(self.prompt), "--model", model]
        if self.tools:
            args += ["--mcp-config", json.dumps({"mcpServers": {"haze": {"type": "sdk", "name": "haze"}}}), "--allowedTools", "mcp__haze"]
        if effort:
            args += ["--effort", effort]
        if thinking:
            args += ["--thinking", "adaptive", "--thinking-display", "summarized"]
        if resume:
            args += ["--resume", resume, "--fork-session"]    # a copy, so rewinding to this point stays possible
        if not save:
            args += ["--no-session-persistence"]
        try:
            self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         env=environment(token), cwd=cwd or HOME, creationflags=tools.NO_WINDOW)
        except OSError as e:
            self.prompt.unlink(missing_ok=True)
            raise ClaudeError(f"Claude Code couldn't start: {e}")
        for work in (self._read, self._read_errors, self._write):
            threading.Thread(target=work, daemon=True).start()
        self._send({"type": "control_request", "request_id": "start", "request": {"subtype": "initialize", "hooks": None}})

    def _send(self, obj):
        self.outbox.put(obj)

    def _write(self):
        """On a thread of its own, so reading never waits for writing. Claude Code writes a lot while it is being sent
        tool results, and when neither side reads, both wait forever."""
        try:
            with self.proc.stdin as pipe:
                while (obj := self.outbox.get()) is not None:
                    pipe.write(json.dumps(obj).encode() + b"\n")
                    pipe.flush()
        except (OSError, ValueError):
            pass                                              # it has ended: _read tells

    def say(self, blocks: list):
        self._send({"type": "user", "message": {"role": "user", "content": blocks}, "parent_tool_use_id": None, "session_id": ""})

    def _read(self):
        with self.proc.stdout as lines:
            for line in lines:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if ev.get("type") == "control_request":
                    self._answer(ev["request_id"], ev["request"])
                elif ev.get("type") == "control_response":
                    self.models = (ev["response"].get("response") or {}).get("models") or self.models
                else:
                    self.sid = ev.get("session_id") or self.sid
                    self.started = self.started or ev.get("subtype") == "init"
                    self.inbox.put(ev)
        self.inbox.put(None)

    def _read_errors(self):
        with self.proc.stderr as lines:
            for line in lines:
                self.errors = (self.errors + line.decode("utf-8", "replace"))[-1500:]

    # ---- the tools it was lent --------------------------------------------
    def _answer(self, request, asked):
        if asked.get("subtype") != "mcp_message":
            return self._send({"type": "control_response", "response": {"subtype": "error", "request_id": request, "error": "not supported"}})
        msg = asked["message"]
        method, params, result = msg.get("method"), msg.get("params") or {}, {}
        if method == "initialize":
            result = {"protocolVersion": params.get("protocolVersion"), "capabilities": {"tools": {}},
                      "serverInfo": {"name": "haze", "version": config.VERSION}}
        elif method == "tools/list":
            result = {"tools": self.tools}
        elif method == "tools/call":
            call = (params.get("_meta") or {}).get("claudecode/toolUseId")
            if not call:
                self.inbox.put({"type": "haze_error", "text": "This Claude Code is too old for Haze Code. Run `claude update` in a terminal."})
                return
            with self.lock:
                self.calls[call] = (request, msg.get("id"))
            return self._deliver(call)
        self._reply(request, msg.get("id", 0), result)

    def _reply(self, request, number, result):
        self._send({"type": "control_response", "response": {"subtype": "success", "request_id": request, "response": {
            "mcp_response": {"jsonrpc": "2.0", "id": number, "result": result}}}})

    def _deliver(self, call):
        """Answer a tool call once both the question and Haze Code's result are there, whichever comes first."""
        with self.lock:
            if call not in self.calls or call not in self.results:
                return
            (request, number), content = self.calls.pop(call), self.results.pop(call)
        self._reply(request, number, {"content": content})

    def give(self, messages: list) -> bool:
        """Hand over the results of the tool calls it waits for. False if these messages are something else."""
        done = [m for m in messages if m["role"] == "tool"]
        if not done or len(done) != len(self.asked) or {m["tool_call_id"] for m in done} != self.asked:
            return False
        results = {m["tool_call_id"]: [{"type": "text", "text": m["content"] or "(empty)"}] for m in done}
        for m in messages:                                    # pictures from tools follow as a message of their own
            if m["role"] != "tool":
                for b in _blocks(m["content"]):
                    results[done[-1]["tool_call_id"]].append(b if b["type"] == "text" else {
                        "type": "image", "data": b["source"]["data"], "mimeType": b["source"]["media_type"]})
        with self.lock:
            self.results.update(results)
        for call in results:
            self._deliver(call)
        return True

    # ---- what Claude says ---------------------------------------------------
    def reply(self, cancel):
        """The API's own events for Claude's next reply, up to its tool calls or the end of its turn."""
        from .llm import Cancelled
        stop = None
        while True:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            try:
                ev = self.inbox.get(timeout=0.15)
            except queue.Empty:
                continue
            if ev is None:
                raise ClaudeError(f"Claude Code stopped unexpectedly. {self.errors.strip()[-600:]}".strip())
            kind = ev.get("type")
            if kind == "stream_event" and not ev.get("parent_tool_use_id"):
                e = ev["event"]
                if e["type"] == "message_delta":
                    stop = e["delta"].get("stop_reason") or stop
                yield e
                if e["type"] == "message_stop" and stop == "tool_use":
                    return
            elif kind == "result":
                if ev.get("is_error"):
                    raise ClaudeError(_plain(ev.get("result") or " ".join(ev.get("errors") or []) or self.errors))
                return
            elif kind == "haze_error":
                raise ClaudeError(ev["text"])
            elif ev.get("subtype") == "api_retry":
                yield {"type": "status", "text": f"Anthropic is busy, trying again ({ev.get('attempt')} of {ev.get('max_retries')})..."}

    def close(self, wait=0.0):
        """End it. After its last reply it gets a moment to finish writing down the conversation."""
        self.outbox.put(None)
        try:
            self.proc.wait(wait)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.prompt.unlink(missing_ok=True)


def _plain(text: str) -> str:
    text = text.strip()
    if re.search(r"API Error: 403\b", text):                  # refused before anyone looked at the token
        return ("Anthropic refused the connection from this PC (error 403). Your token may be fine: a VPN, a firewall or this network can be "
                f"blocking it. Try another network, such as a phone hotspot.\n{text[:300]}")
    if re.search(r"authenticat|not logged in|/login|\b401\b", text, re.I):       # its own advice, to sign in, is wrong here
        return "Anthropic didn't accept your Claude token. Paste it again in Settings, Models, in case part of it was cut off. If that doesn't help, make a new one with Get a token."
    return text[:600] or "Claude Code ran into a problem and didn't say what it was."


# --- conversations ---------------------------------------------------------------

def _load() -> dict:
    try:
        return json.loads(_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(threads: dict):
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = _FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(threads), encoding="utf-8")
    tmp.replace(_FILE)


def _copies(sid: str) -> list[Path]:
    return list((HOME / "config" / "projects").glob(f"*/{sid}*")) if re.fullmatch(r"[\w-]{8,}", sid) else []


def _drop(threads: dict, marks: list):
    for mark in marks:
        for p in _copies(threads.pop(mark)[1]):
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)


def _remember(session: str, mark: str, sid: str):
    with _lock:
        threads = _load()
        threads[mark] = [session, sid, time.time()]
        mine = sorted((k for k, v in threads.items() if v[0] == session), key=lambda k: threads[k][2])
        _drop(threads, mine[:-KEEP])
        _save(threads)


def forget(session: str) -> None:
    """Delete Claude Code's copies of a session."""
    finish(session)
    with _lock:
        threads = _load()
        mine = [k for k, v in threads.items() if v[0] == session]
        if mine:
            _drop(threads, mine)
            _save(threads)


def finish(session: str) -> None:
    """End what still waits for tool results: the request is over (stopped, or out of steps)."""
    with _lock:
        runs = _waiting.pop(session, [])
    for run in runs:
        run.close()


def _marks(system: str, messages: list) -> list[str]:
    """A fingerprint of the conversation after each message."""
    out, h = [], hashlib.sha256(system.encode())
    for m in messages:
        h.update(json.dumps([m["role"], m.get("content") or "", m.get("tool_call_id"), [
            [c["id"], c["function"]["name"], c["function"]["arguments"]] for c in m.get("tool_calls") or []]]).encode())
        out.append(h.hexdigest())
    return out


def _blocks(content) -> list:
    from .llm import _blocks as blocks
    return blocks(content)


def _tell(messages: list) -> list:
    """What Claude Code hasn't seen yet, as one message: earlier rounds as text, then what the user says now."""
    now = len(messages)
    while now and messages[now - 1]["role"] == "user":
        now -= 1
    out = [b for m in messages[now:] for b in _blocks(m["content"])]
    if not now and out:
        return out
    past = []
    for m in messages[:now]:
        text = "\n".join(b["text"] if b["type"] == "text" else "[image]" for b in _blocks(m.get("content")))
        if m["role"] == "tool":
            past.append(f"Result of {m.get('name') or 'the tool'}:\n{text or '(empty)'}")
        elif text:
            past.append(f"{'User' if m['role'] == 'user' else 'You'}: {text}")
        past += [f"You used the tool {c['function']['name']} with {c['function']['arguments']}" for c in m.get("tool_calls") or []]
    return [{"type": "text", "text": "[Haze note] This already happened in our conversation. It is a record, so don't answer it or copy its form.\n"
             "<record>\n" + "\n\n".join(past) + "\n</record>"}] + (out or [{"type": "text", "text": "Carry on with the task from here."}])


def chat(t, messages, schemas, *, cancel=None, think=True, effort=None, **_):
    """llm.stream_chat for a Claude plan. Same messages in, same events out."""
    from . import llm
    system = next((m["content"] for m in messages if m["role"] == "system"), "")
    talk = [m for m in messages if m["role"] != "system"]
    marks = _marks(system, talk)
    last = max((i for i, m in enumerate(talk) if m["role"] == "assistant"), default=-1)
    run = None
    if last >= 0 and schemas:
        with _lock:
            waiting = _waiting.get(t.session, [])
            run = next((r for r in waiting if r.mark == marks[last]), None)
            if run:
                waiting.remove(run)
        if run and not run.give(talk[last + 1:]):
            run.close()
            run = None
    levels = t.model.get("effort") or []
    level = effort if think else "low"                       # these models can't stop thinking, only think less
    options = {"effort": (level if level in levels else levels[-1]) if level and levels else None, "thinking": bool(t.model.get("thinking") and think),
               "cwd": t.root or None, "save": bool(schemas and t.session)}
    known, sid = -1, None
    if not run and options["save"]:
        threads = _load()
        known = next((i for i in range(last, -1, -1) if marks[i] in threads and _copies(threads[marks[i]][1])), -1)
        sid = threads[marks[known]][1] if known >= 0 else None
    while True:
        if not run:
            run = Run(t.key, t.model["remote"], system, schemas, resume=sid, **options)
            run.say(_tell(talk[known + 1:]))
        kept = False
        try:
            for kind, val in llm.read_anthropic(t, run.reply(cancel)):
                if kind == "done":
                    msg = val["message"]
                    msg.pop("thinking_blocks", None)          # Claude Code keeps those itself
                    for c in msg.get("tool_calls") or []:
                        c["function"]["name"] = c["function"]["name"].removeprefix(PREFIX)
                    mark = _marks(system, talk + [msg])[-1]
                    if msg.get("tool_calls"):
                        run.mark, run.asked, kept = mark, {c["id"] for c in msg["tool_calls"]}, True
                        with _lock:
                            _waiting.setdefault(t.session, []).append(run)
                    else:
                        run.close(wait=5)
                        if options["save"] and run.sid:
                            _remember(t.session, mark, run.sid)
                yield kind, val
            return
        except ClaudeError:
            if not sid or run.started:                        # it did open the conversation, so this is a real problem
                raise
            run.close()
            run, known, sid = None, -1, None                  # its copy can't be opened any more: tell it everything instead
        finally:
            if run and not kept:
                run.close()


# --- connecting ---------------------------------------------------------------

def models(token: str) -> list[dict]:
    """Check a token with one tiny message and list the plan's models."""
    if not token:                                             # Claude Code would answer that you have to sign in
        raise ClaudeError("Paste your Claude token first. One you made on another PC works here too, and you don't have to sign in to Claude Code.")
    run = Run(token, "haiku", "Reply with: OK", thinking=False)
    late = threading.Event()
    timer = threading.Timer(60, late.set)
    timer.start()
    try:
        from .llm import Cancelled
        run.say([{"type": "text", "text": "Hi"}])
        try:
            for _ in run.reply(late):
                pass
        except Cancelled:
            raise ClaudeError("Claude Code didn't answer within a minute. Check your internet connection and try again.")
        except ClaudeError as e:
            if "didn't accept" in str(e) and len(token) < WHOLE:
                raise ClaudeError(f"Only part of your Claude token arrived: {len(token)} characters, and a whole one has {WHOLE}. "
                                  "Copy all of it, also when it goes over two lines, and paste it again.")
            raise
    finally:
        timer.cancel()
        run.close()
    return [{"remote": m["value"], "name": "Claude " + m.get("displayName", m["value"]), "about": m.get("description", "").replace(" \u00b7 ", ", "),
             "ctx": 200_000, "vision": True, "thinking": bool(m.get("supportsAdaptiveThinking")),
             "effort": [e for e in ("low", "medium", "high", "max") if e in (m.get("supportedEffortLevels") or [])]}
            for m in run.models if m.get("value") and m["value"] != "default"]
