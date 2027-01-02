"""Local HTTP server: static UI, JSON API, and a server-sent-event stream.

Binds to 127.0.0.1 only. Every API call needs the per-launch token that is baked into
the page, and the Host header must be local, so other websites open in a browser can't
drive the agent (which can run shell commands).
"""
import json
import mimetypes
import os
import queue
import re
import secrets
import sys
import threading
import webbrowser
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import agent, basalt, browser, config, engine, firstrun, hooks, library, mcp, skills, stacks, sysinfo, tools, window
from .bus import bus

TOKEN = secrets.token_urlsafe(24)
ALLOWED_HOSTS = {f"127.0.0.1:{config.PORT}", f"localhost:{config.PORT}"}


def _engine_listener(status):
    bus.publish("engine", status)


def _download_listener(model_id, job):
    bus.publish("download", {"model": model_id, "job": job})


engine.main.listeners.append(_engine_listener)
engine.eye.listeners.append(lambda st: bus.publish("eye", st))
library.downloads.listeners.append(_download_listener)


def state():
    settings = config.load_settings()
    return {
        "version": config.VERSION,
        "settings": {**settings, "model": stacks.usable(settings["model"])},
        "stacks": stacks.catalog(),
        "pair": stacks.offered() and {k: basalt.CHECKER[k] for k in ("name", "size_gb")},
        "roles": [{"id": r, "name": name, "about": about} for r, (name, about, _) in stacks.ROLES.items()],
        "models": [library.public(m) for m in library.catalog()],
        "engine": engine.main.status(),
        "eye": engine.eye.status(),
        "downloads": library.downloads.jobs,
        "waiting": firstrun.wanted(),
        "machine": sysinfo.summary(),
        "sessions": agent.sessions.listing(),
        "engine_installed": engine.SERVER_EXE.is_file(),
        "fast": not library.get_model(basalt.MODEL["id"]) and basalt.supported() and {k: basalt.MODEL[k] for k in ("name", "size_gb")},
    }


def extras(root=""):
    """What the settings dialog shows besides the normal state."""
    try:
        mine, broken = hooks.configured(), ""
    except ValueError as e:
        mine, broken = [], str(e)
    return {
        "prompt": agent.SYSTEM, "placeholders": agent.PLACEHOLDERS,
        "mcp": mcp.status(),
        "skills": [{k: s[k] for k in ("name", "description", "where", "folder")} for s in skills.find(root)],
        "hooks": mine, "hooks_error": broken,
        "engine_mb": 670 if len(engine.engine_files()) > 1 else 31,
    }


def _check_settings(b: dict) -> dict:
    kinds = {"mode": str, "think": bool, "effort": str, "max_steps": int, "system_prompt": str, "instructions": str, "motion": bool,
             "theme": str, "font": str, "scale": int, "personality": str, "mcp_off": list, "skills_off": list, "model": str}
    out = {k: v for k, v in b.items() if k in kinds}
    for k, v in out.items():
        if type(v) is not kinds[k]:
            raise ValueError(f"wrong kind of value for {k}")
    if out.get("mode") not in (None, "plan", "ask", "auto-edit"):
        raise ValueError("bypass can only be switched on inside a session")
    if out.get("effort", "low") not in agent.EFFORT:
        raise ValueError("unknown effort level")
    if out.get("personality", "default") not in agent.PERSONALITY:
        raise ValueError("unknown personality")
    if not re.fullmatch(r"[a-z-]{1,20}", out.get("theme", "dark")) or not re.fullmatch(r"[a-z-]{1,20}", out.get("font", "windows")):
        raise ValueError("unknown theme or font")         # both end up in the page's HTML
    if "scale" in out:
        out["scale"] = max(50, min(out["scale"], 200))
    if "max_steps" in out:
        out["max_steps"] = max(5, min(out["max_steps"], 500))
    if out.get("system_prompt", "").strip() == agent.SYSTEM.strip():
        out["system_prompt"] = ""             # unchanged, so future improvements to the built-in one still arrive
    return out


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    # ---- plumbing -------------------------------------------------------
    def _send(self, code, body: bytes, ctype="application/json", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 60_000_000:
            raise ValueError("request too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def _authorized(self, query=None):
        if self.headers.get("Host") not in ALLOWED_HOSTS:
            return False
        tok = self.headers.get("X-Haze-Token") or (query or {}).get("token", [""])[0]
        return secrets.compare_digest(tok or "", TOKEN)

    # ---- GET ------------------------------------------------------------
    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            if self.headers.get("Host") not in ALLOWED_HOSTS:
                return self._send(403, b"forbidden", "text/plain")
            s = config.load_settings()          # the look is in the page from the start, so nothing flashes
            html = (config.UI / "index.html").read_text(encoding="utf-8").replace("__HAZE_TOKEN__", TOKEN).replace(
                'data-theme="dark" data-font="dyslexic"', f'data-theme="{escape(str(s["theme"]))}" data-font="{escape(str(s["font"]))}"', 1)
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        if u.path.startswith("/ui/"):
            f = (config.UI / u.path[4:]).resolve()
            if config.UI.resolve() not in f.parents or not f.is_file():
                return self._send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            return self._send(200, f.read_bytes(), ctype)
        if u.path == "/api/ping":
            return self._json({"haze": str(config.PROJECT)})
        if not self._authorized(q):
            return self._json({"error": "unauthorized"}, 401)
        if u.path == "/api/events":
            return self._events()
        if u.path == "/api/state":
            return self._json(state())
        if u.path == "/api/extras":
            return self._json(extras(q.get("root", [""])[0]))
        if u.path == "/api/search":
            return self._json({"sessions": agent.sessions.search(q.get("q", [""])[0])})
        if u.path.startswith("/api/session/"):
            sid = u.path.split("/")[3]
            try:
                if u.path.endswith("/files"):
                    return self._json({"files": tools.find_files(agent.sessions.get(sid).root, q.get("q", [""])[0])})
                return self._json(agent.sessions.get(sid).snapshot())
            except FileNotFoundError:
                return self._json({"error": "no such session"}, 404)
        if u.path == "/api/engine/log":
            which = engine.eye if q.get("which", [""])[0] == "eye" else engine.main
            return self._json({"log": which.log_tail(int(q.get("n", ["60"])[0]))})
        return self._json({"error": "not found"}, 404)

    def _events(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        q = bus.subscribe()
        try:
            self.wfile.write(b"retry: 1500\n\n")
            self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=15)
                    self.wfile.write(f"data: {msg}\n\n".encode("utf-8"))
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (OSError, ConnectionError):
            pass
        finally:
            bus.unsubscribe(q)

    # ---- POST -----------------------------------------------------------
    def do_POST(self):
        u = urlparse(self.path)
        if not self._authorized():
            return self._json({"error": "unauthorized"}, 401)
        try:
            body = self._body()
        except Exception as e:
            return self._json({"error": str(e)}, 400)
        try:
            return self._route_post(u.path, body)
        except Exception as e:
            return self._json({"error": str(e) or type(e).__name__}, 400)

    def _route_post(self, path, b):
        parts = path.strip("/").split("/")
        if path == "/api/session":
            s = agent.sessions.create(b.get("root") or str(Path.home()))
            return self._json(s.snapshot())
        if path == "/api/pick-folder":
            return self._json({"path": window.pick_folder()})
        if path == "/api/settings":
            return self._json(config.save_settings(**_check_settings(b)))
        if parts[:2] == ["api", "models"]:
            return self._json(self._models(parts[2], b))
        if path == "/api/stacks/save":
            return self._json(stacks.put(b.get("name", ""), b.get("roles") or {}, b.get("id", "")))
        if path == "/api/stacks/pair":
            return self._json(stacks.take_offer())
        if path == "/api/stacks/remove":
            builder = stacks.model_for(b["id"])
            stacks.remove(b["id"])
            agent.sessions.replace_model(b["id"], builder)
            if config.load_settings()["model"] == b["id"]:
                config.save_settings(model=builder)
            return self._json({"ok": True})
        if parts[:2] == ["api", "mcp"]:
            return self._json(self._mcp(parts[2], b))
        if parts[:2] == ["api", "skills"]:
            return self._json(self._skills(parts[2], b))
        if path == "/api/hooks/save":
            hooks.save(b)
            return self._json({"hooks": hooks.configured()})
        if path == "/api/hooks/delete":
            hooks.delete(b["id"])
            return self._json({"hooks": hooks.configured()})
        if path == "/api/browser":
            browser.reply(b["id"], b.get("result"), b.get("error"))
            return self._json({"ok": True})
        if path == "/api/engine/load":
            engine.main.load(stacks.model_for(b["model"]))
            return self._json(engine.main.status())
        if path == "/api/engine/unload":
            engine.main.unload()
            return self._json(engine.main.status())
        if path == "/api/engine/install":
            engine.install()
            return self._json({"ok": True})
        if path == "/api/open-url":
            if not re.match(r"https?://[^/]", b.get("url", "")):
                raise ValueError("only web links can be opened")
            webbrowser.open(b["url"])
            return self._json({"ok": True})
        if path == "/api/flash":
            window.flash()
            return self._json({"ok": True})
        if path == "/api/engine/fast":
            if not library.get_model(basalt.MODEL["id"]):
                library.put(basalt.MODEL)
            if not engine.SERVER_EXE.is_file():                     # it brings NVIDIA's cuBLAS, which Basalt needs too
                engine.install()
            library.downloads.start(basalt.MODEL["id"])
            return self._json({"ok": True})
        if path == "/api/download":
            library.downloads.start(b["model"])
            return self._json({"ok": True})
        if path == "/api/download/cancel":
            library.downloads.cancel(b["model"])
            firstrun.drop(b["model"])
            return self._json({"ok": True})
        if path == "/api/sysinfo/refresh":
            sysinfo.get(refresh=True)
            return self._json({"machine": sysinfo.summary()})
        if len(parts) >= 4 and parts[:2] == ["api", "session"]:
            sid, action = parts[2], parts[3]
            s = agent.sessions.get(sid)
            if action == "message":
                if s.busy:
                    return self._json({"error": "busy"}, 409)
                s.submit(b.get("text", ""), b.get("images") or [])
                return self._json({"ok": True})
            if action == "build":
                s.build_plan()
                return self._json({"ok": True})
            if action == "stop":
                s.stop()
                return self._json({"ok": True})
            if action == "approve":
                s.decide(b["id"], b.get("decision", "deny"), b.get("note", ""))
                return self._json({"ok": True})
            if action == "settings":
                if "mode" in b:
                    s.set_mode(b["mode"])
                if "model" in b:
                    s.set_model(b["model"])
                if "effort" in b:
                    s.set_effort(b["effort"])
                if "think" in b:
                    s.set_think(b["think"])
                return self._json(s.snapshot())
            if action == "rename":
                s.rename(b.get("title", ""))
                return self._json(s.brief())
            if action == "undo":
                s.undo(b["item"])
                return self._json({"ok": True})
            if action == "rewind":
                return self._json(s.rewind(b["item"], bool(b.get("files"))))
            if action == "branch":
                return self._json(s.branch(b["item"]).snapshot())
            if action == "open-folder":
                os.startfile(s.root)
                return self._json({"ok": True})
            if action == "delete":
                agent.sessions.delete(sid)
                return self._json({"ok": True})
            if action == "console":
                # console panel commands: shown to the user, not added to the model's context
                cmd = b.get("command", "")
                threading.Thread(target=tools.run_user_command, args=(s.ctx, cmd), daemon=True).start()
                return self._json({"ok": True})
        return self._json({"error": "not found"}, 404)

    def _models(self, action, b):
        if action == "pick":
            path = b.get("path") or window.pick_file("Choose a model file", "Model files (GGUF)", "*.gguf")
            return {"model": library.public(library.add_file(path)) if path else None}
        if action == "find":                    # a pasted link or owner/name opens that model, anything else searches
            repo = library.repo_of(b["query"])
            return {"repo": repo, "files": library.hf_files(repo)} if repo else {"found": library.hf_search(b["query"])}
        if action == "get":
            return {"model": library.hf_download(b["repo"], b["file"])["id"]}
        if action == "change":
            library.change(b["id"], **{k: v for k, v in b.items() if k != "id"})
            return {"ok": True}
        if action == "remove":
            if (engine.main.model or {}).get("id") == b["id"]:
                engine.main.unload()
            library.downloads.cancel(b["id"])
            firstrun.drop(b["id"])
            library.remove(b["id"], bool(b.get("files")))
            return {"ok": True}
        raise ValueError("unknown action")

    def _mcp(self, action, b):
        if action == "add":
            mcp.add(mcp.parse(b["text"]))
        elif action == "remove":
            mcp.remove(b["name"])
        elif action == "retry":
            mcp.drop(b["name"])
        elif action != "connect":
            raise ValueError("unknown action")
        mcp.connect()
        return {"mcp": mcp.status()}

    def _skills(self, action, b):
        if action == "save":
            skills.save(b["name"], b.get("description", ""), b.get("body", ""))
        elif action == "read":
            return next({k: s[k] for k in ("name", "description", "body")} for s in skills.find(b.get("root", "")) if s["name"] == b["name"])
        elif action == "delete":
            skills.delete(b["name"])
        elif action == "import":
            path = window.pick_folder("Choose a skill folder (it has a SKILL.md inside)")
            if path:
                skills.bring(path)
        elif action == "open":
            os.startfile(config.SKILLS)
        else:
            raise ValueError("unknown action")
        return {"skills": extras(b.get("root", ""))["skills"]}


class _Server(ThreadingHTTPServer):
    allow_reuse_address = False         # on Windows "reuse" would let two programs share the port

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):      # a closed window is not an error
            super().handle_error(request, client_address)


def serve():
    httpd = _Server(("127.0.0.1", config.PORT), Handler)
    httpd.daemon_threads = True
    return httpd
