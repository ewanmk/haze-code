"""MCP servers: extra tools from other programs or web services, set up by the user in HAZE_HOME/mcp.json.

The file has the usual {"mcpServers": {name: {command, args, env} or {url, headers}}} form, so a snippet from any
server's README can be pasted in. Servers in a project folder are never started on their own: a downloaded
project must not get to run programs.
"""
import json
import os
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from . import config

_FILE = config.HOME / "mcp.json"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
HELLO = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "haze-code", "version": config.VERSION}}
DIRECT_LIMIT = 9000         # characters of tool descriptions a model gets up front; above that it looks tools up


class McpError(Exception):
    pass


def configured() -> dict:
    try:
        return json.loads(_FILE.read_text(encoding="utf-8")).get("mcpServers") or {}
    except (OSError, ValueError, AttributeError):
        return {}


def parse(text: str) -> dict:
    """Servers from pasted JSON: the whole file, just the inner part, or one server's settings."""
    text = text.strip().rstrip(",")
    if text and not text.startswith("{"):
        text = "{" + text + "}"
    try:
        d = json.loads(text)
    except ValueError as e:
        raise ValueError(f"That isn't valid JSON ({e}).")
    d = d.get("mcpServers") or d.get("servers") or d
    if isinstance(d.get("command"), str) or isinstance(d.get("url"), str):
        base = d.get("name") or (d.get("args") or [d.get("url") or d["command"]])[-1]
        d = {re.sub(r"[^\w-]+", "-", str(base)).strip("-")[-30:]: d}
    for name, c in d.items():
        if not isinstance(c, dict) or not (isinstance(c.get("command"), str) or isinstance(c.get("url"), str)):
            raise ValueError(f"\"{name}\" needs a \"command\" or a \"url\".")
    return d


def add(servers: dict) -> None:
    _write({**configured(), **servers})
    for name in servers:
        drop(name)


def remove(name: str) -> None:
    _write({k: v for k, v in configured().items() if k != name})
    drop(name)


def _write(servers):
    _FILE.write_text(json.dumps({"mcpServers": servers}, indent=2, ensure_ascii=False), encoding="utf-8")


class Server:
    """One connection. Programs talk over stdin/stdout, one JSON message per line; web services over HTTP."""

    def __init__(self, name: str, conf: dict):
        self.name, self.conf = name, conf
        self.tools: list[dict] = []
        self.proc, self.session, self.next_id = None, "", 0
        self.waiting: dict[int, dict] = {}
        self.lock, self.said = threading.Lock(), deque(maxlen=12)

    def start(self):
        if self.conf.get("command"):
            exe = shutil.which(os.path.expandvars(self.conf["command"]))
            if not exe:
                raise McpError(f"\"{self.conf['command']}\" isn't installed on this PC, or isn't on the PATH.")
            env = {**os.environ, **{k: os.path.expandvars(str(v)) for k, v in (self.conf.get("env") or {}).items()}}
            self.proc = subprocess.Popen([exe, *map(str, self.conf.get("args") or [])], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, env=env, cwd=self.conf.get("cwd") or str(config.HOME), creationflags=NO_WINDOW)
            threading.Thread(target=self._listen, args=(self.proc,), daemon=True).start()
            threading.Thread(target=lambda err: [self.said.append(x.decode("utf-8", "replace").rstrip()) for x in err],
                             args=(self.proc.stderr,), daemon=True).start()
        self.request("initialize", HELLO, 60)           # the first start may have to download the server
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        cursor, tools = None, []
        while True:
            page = self.request("tools/list", {"cursor": cursor} if cursor else {}, 30)
            tools += page.get("tools") or []
            cursor = page.get("nextCursor")
            if not cursor or len(tools) > 500:
                break
        self.tools = tools

    def alive(self):
        return self.proc is None or self.proc.poll() is None

    def _listen(self, proc):
        for raw in proc.stdout:
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            if "method" in msg and "id" in msg:          # it asks us something: only a ping gets a yes
                self._post({"jsonrpc": "2.0", "id": msg["id"], **({"result": {}} if msg["method"] == "ping" else {
                    "error": {"code": -32601, "message": "not supported"}})})
            elif msg.get("id") in self.waiting:
                slot = self.waiting[msg["id"]]
                slot["reply"] = msg
                slot["event"].set()
        for slot in list(self.waiting.values()):         # it quit: nobody will answer any more
            slot["event"].set()

    def _post(self, msg, timeout=30):
        if self.proc:
            try:
                with self.lock:
                    self.proc.stdin.write(json.dumps(msg).encode() + b"\n")
                    self.proc.stdin.flush()
            except OSError:
                raise McpError(self._quit())
            return None
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "User-Agent": "haze-code",
                   "MCP-Protocol-Version": HELLO["protocolVersion"], **(self.conf.get("headers") or {})}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        try:
            with urllib.request.urlopen(urllib.request.Request(self.conf["url"], json.dumps(msg).encode(), headers), timeout=timeout) as r:
                self.session = r.headers.get("Mcp-Session-Id") or self.session
                if "id" not in msg:
                    return None
                if "event-stream" not in (r.headers.get("Content-Type") or ""):
                    return json.loads(r.read())
                for line in r:
                    if line.startswith(b"data:"):
                        reply = json.loads(line[5:])
                        if reply.get("id") == msg["id"]:
                            return reply
        except urllib.error.HTTPError as e:
            raise McpError("It wants you to sign in. Add its key under \"headers\"." if e.code in (401, 403) else f"It answered with an error ({e.code}).")
        except (OSError, ValueError) as e:
            raise McpError(f"Couldn't reach it: {e}")
        raise McpError("It closed the connection without answering.")

    def _quit(self):
        return "The server stopped." + (" It said: " + " ".join(self.said)[-400:] if self.said else "")

    def request(self, method, params, timeout=120, cancel=None):
        with self.lock:
            self.next_id += 1
            n = self.next_id
        msg = {"jsonrpc": "2.0", "id": n, "method": method, "params": params}
        if self.proc:
            slot = self.waiting[n] = {"event": threading.Event(), "reply": None}
            try:
                self._post(msg)
                for _ in range(int(timeout * 4)):
                    if slot["event"].wait(0.25) or (cancel and cancel.is_set()):
                        break
                reply = slot["reply"]
            finally:
                del self.waiting[n]
            if reply is None:
                if cancel and cancel.is_set():
                    raise McpError("Stopped by the user.")
                raise McpError(self._quit() if not self.alive() else f"No answer after {timeout} seconds.")
        else:
            reply = self._post(msg, timeout)
        if reply.get("error"):
            raise McpError(str(reply["error"].get("message") or reply["error"])[:500])
        return reply.get("result") or {}

    def stop(self):
        if self.proc and self.proc.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True, creationflags=NO_WINDOW)


_live: dict[str, Server] = {}
_errors: dict[str, str] = {}
_told: set[str] = set()
_gate = threading.Lock()


def pending() -> bool:
    """Is there a server that should be running and hasn't been tried yet?"""
    off = set(config.load_settings()["mcp_off"])
    conf = configured()
    return any(n not in off and n not in _errors and (n not in _live or not _live[n].alive()) for n in conf) or any(
        n not in conf or n in off for n in _live)


def new_errors() -> list[tuple[str, str]]:
    """Failures the user hasn't been told about in a chat yet."""
    out = [(n, e) for n, e in _errors.items() if n not in _told]
    _told.update(n for n, _ in out)
    return out


def connect() -> None:
    """Start every server that is switched on and not running yet, all at the same time. One that failed is left
    alone until the user presses Retry or changes it (which calls drop)."""
    with _gate:
        conf, off = configured(), set(config.load_settings()["mcp_off"])
        for name in list(_live):
            if name not in conf or name in off or _live[name].conf != conf[name] or not _live[name].alive():
                _live.pop(name).stop()
        todo = [n for n in conf if n not in off and n not in _live and n not in _errors]

        def go(name):
            s = Server(name, conf[name])
            try:
                s.start()
                _live[name] = s
            except Exception as e:
                s.stop()
                _errors[name] = str(e) or type(e).__name__
        if todo:
            with ThreadPoolExecutor(len(todo)) as pool:
                list(pool.map(go, todo))


def drop(name):
    s = _live.pop(name, None)
    _errors.pop(name, None)
    _told.discard(name)
    if s:
        s.stop()


def stop_all():
    for name in list(_live):
        drop(name)


def status() -> list[dict]:
    off = set(config.load_settings()["mcp_off"])
    return [{"name": n, "on": n not in off, "what": c.get("url") or " ".join([c["command"], *map(str, c.get("args") or [])]),
             "state": "off" if n in off else "ready" if n in _live else "error" if n in _errors else "idle", "error": _errors.get(n, ""),
             "tools": [t["name"] for t in _live[n].tools] if n in _live else []} for n, c in configured().items()]


# --- as tools for the model ---------------------------------------------------------

def _wire_name(server, tool):
    return re.sub(r"[^\w-]", "_", f"mcp__{server}__{tool}")[:64]


def _all():
    return {_wire_name(s.name, t["name"]): (s, t) for s in list(_live.values()) for t in s.tools}


def schemas() -> list[dict]:
    """One entry per tool, or a single look-up tool when there are too many for a small model's context."""
    direct = [{"type": "function", "function": {"name": n, "description": (t.get("description") or t["name"])[:600],
               "parameters": t.get("inputSchema") or {"type": "object", "properties": {}}}} for n, (_, t) in _all().items()]
    if not direct or len(json.dumps(direct)) <= DIRECT_LIMIT:
        return direct
    names = "; ".join(f"{s.name}: {', '.join(t['name'] for t in s.tools)}" for s in _live.values())
    return [{"type": "function", "function": {"name": "mcp", "description":
             "Tools from connected servers. Call it without args to see what a tool needs, then again with args. " + names[:3000],
             "parameters": {"type": "object", "properties": {"server": {"type": "string"}, "tool": {"type": "string"}, "args": {
                 "type": "object", "description": "The tool's arguments"}}, "required": ["server", "tool"]}}}]


def resolve(name: str, args: dict):
    """(server, tool, arguments) for a call the model made. Arguments are None when it only asks for a description."""
    if name == "mcp":
        s = _live.get(str(args.get("server")))
        t = next((t for t in s.tools if t["name"] == args.get("tool")), None) if s else None
        if not t:
            raise McpError("No such server or tool.")
        return s, t, args.get("args")
    if name not in _all():
        raise McpError("That server isn't connected any more.")
    return (*_all()[name], args)


def call(name: str, args: dict, cancel=None) -> tuple[str, list, bool]:
    """(text, images as data URLs, ok)"""
    s, t, given = resolve(name, args)
    if given is None:
        return f"{t.get('description') or t['name']}\nArguments: {json.dumps(t.get('inputSchema') or {})}", [], True
    r = s.request("tools/call", {"name": t["name"], "arguments": given}, 300, cancel)
    text, images = [], []
    for c in r.get("content") or []:
        if c.get("type") == "text":
            text.append(c["text"])
        elif c.get("type") == "image":
            images.append(f"data:{c.get('mimeType', 'image/png')};base64,{c['data']}")
        elif c.get("type") == "resource":
            text.append((c.get("resource") or {}).get("text") or f"[file {(c.get('resource') or {}).get('uri')}]")
        else:
            text.append(f"[{c.get('type')} {c.get('uri', '')}]")
    if not text and r.get("structuredContent"):
        text.append(json.dumps(r["structuredContent"]))
    return "\n".join(text) or ("(image)" if images else "(empty)"), images, not r.get("isError")
