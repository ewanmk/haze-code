"""Give one task to one copy of Haze Code, without its window, and write down everything that happened.

    python worker.py job.json

run.py starts one of these per task. The model server is already running; the real agent loop, tools, prompts and
context rules are used as they are. Only what belongs to the PC around them is replaced: the engine, the web (a
benchmark must not depend on it, or find the answers there) and the questions to the user.
"""
import importlib
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
out, home = Path(job["out"]), Path(job["home"])
variant = {**job.get("variant", {})}

# --- a Haze Code home of its own -------------------------------------------------
os.environ["HAZE_HOME"], os.environ["HAZE_PORT"] = str(home), str(21000 + job["slot"] * 10)
(home / "cache").mkdir(parents=True, exist_ok=True)
weights = home / "Qwen4-35B-A3B.gguf"
weights.touch()
model = {"id": "bench", "name": "Qwen4 35B-A3B", "files": {"model": str(weights)}, "kind": "moe", "size_gb": 35.5, "ctx": 65536,
         "vision": False, "thinking": True, "sampling": {"temperature": 0.6, "top_p": 0.95, "top_k": 20, "min_p": 0.0},
         **job.get("model", {}), **variant.get("model", {})}
others = []                                                 # the other models of a stack: {"id", "name", "file", "port", ...}
for m in variant.get("models", []):
    (home / m["file"]).touch()
    others.append({**model, "sampling": {}, **m, "files": {"model": str(home / m["file"])}})
(home / "models.json").write_text(json.dumps([model, *others]), encoding="utf-8")
if variant.get("stack"):                                    # {role: model id}
    (home / "stacks.json").write_text(json.dumps([{"id": "stack-bench", "name": "Bench", "roles": variant["stack"]}]), encoding="utf-8")
(home / "settings.json").write_text(json.dumps({"model": "stack-bench" if variant.get("stack") else variant.get("use", "bench"), "mode": "bypass", "think": True, "effort": "medium",
                                                **variant.get("settings", {})}), encoding="utf-8")
(home / "cache" / "sysinfo.json").write_text(json.dumps({
    "os": "Ubuntu 24.04", "build": "24.04", "arch": "x64", "cpu": "AMD Ryzen 7", "cores": 8, "threads": 16, "ram_gb": 64, "ram_type": 34,
    "disk_free_gb": 200, "gpus": [], "python": "3.11", "node": "18", "git": True, "rg": True, "pwsh": True, "probed": time.time()}), encoding="utf-8")
sys.path.insert(0, job["haze"])

if os.name != "nt":                                         # the parts of Windows that the agent loop touches
    import ctypes
    import types
    from unittest.mock import MagicMock
    ctypes.windll = ctypes.WinDLL = MagicMock()
    sys.modules["haze.window"] = types.ModuleType("haze.window")
    sys.modules["haze.window"].__getattr__ = lambda name: (lambda *a, **k: None)
    real_popen = subprocess.Popen

    class Popen(real_popen):                                # each command in a group of its own, so that it can be ended as a whole
        def __init__(self, *a, creationflags=0, **k):
            k.setdefault("start_new_session", True)
            super().__init__(*a, **k)
    subprocess.Popen = Popen

from haze import agent, engine, library, llm, tools, web  # noqa: E402

# --- the engine is somewhere else --------------------------------------------------
engine.API_KEY = job.get("key", "bench")
engine.main.port = int(job["port"])
engine.main.model = {**model}
engine.main.state = "ready"
engine.main._emit = lambda: None
ports, swaps = {m["id"]: m["port"] for m in others}, []


def _load(model_id):
    swaps.append(model_id)
    engine.main.model = {**library.get_model(model_id)}


engine.main.load = _load                                    # every model has a server of its own here, so a change is only counted
llm.target = lambda m: llm.Target(f"http://127.0.0.1:{ports.get(m['id'], job['port'])}", engine.API_KEY, m)


def _kill(pid):
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except OSError:
        pass


if os.name != "nt":
    tools.kill_tree = _kill

# --- no web ------------------------------------------------------------------------


def _offline(*_, **__):
    raise OSError("there is no internet connection on this machine")


web.search = web.fetch_text = web.http_get = _offline

# --- measure every request -----------------------------------------------------------
requests, real_events = [], llm._events


def _events(t, path, body, headers, cancel):
    body["id_slot"] = job["slot"]
    body.update(job.get("body", {}))
    for k in job.get("drop", []):
        body.pop(k, None)
    started, first, last = time.time(), None, {}
    for ev in real_events(t, path, body, headers, cancel):
        first = first or time.time()
        last["timings"] = ev.get("timings") or last.get("timings")
        last["usage"] = ev.get("usage") or last.get("usage")
        yield ev
    tm, us = last.get("timings") or {}, last.get("usage") or {}
    cached = tm.get("cache_n", (us.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    requests.append({"model": t.model.get("id", "bench"), "read": tm.get("prompt_n", (us.get("prompt_tokens") or 0) - cached), "cached": cached,
                     "wrote": tm.get("predicted_n", us.get("completion_tokens") or 0), "ttft": round((first or time.time()) - started, 3),
                     "secs": round(time.time() - started, 3), "pp_ms": tm.get("prompt_ms"), "tg_ms": tm.get("predicted_ms"),
                     "drafted": tm.get("draft_n", 0), "accepted": tm.get("draft_n_accepted", 0)})


llm._events = _events

if variant.get("stack") and hasattr(agent.Session, "_stage"):
    real_stage, seen = agent.Session._stage, set()

    def _stage(self, *a):
        """Keep the project as the builder left it, so that run.py can judge what the other models added."""
        kept, asked = home.parent / "before", sum(i["kind"] == "user" for i in self.display)
        if asked not in seen:                                # several prompts: the last one counts
            seen.add(asked)
            shutil.rmtree(kept, ignore_errors=True)
            shutil.copytree(job["cwd"], kept, symlinks=True)
            (out / "before-final.txt").write_text(next((i["text"] for i in reversed(self.display) if i["kind"] == "assistant" and i.get("text")), ""), encoding="utf-8")
        return real_stage(self, *a)
    agent.Session._stage = _stage

if variant.get("patch"):                                    # quick experiments: code that changes the loaded modules
    exec(compile(Path(variant["patch"]).read_text(encoding="utf-8"), variant["patch"], "exec"),
         {"agent": agent, "engine": engine, "llm": llm, "tools": tools, "importlib": importlib})

# --- run -------------------------------------------------------------------------------
s = agent.Session(job["cwd"])
s.mode = "bypass"
s.wait_for_user = lambda card, status: {"decision": "skip", "note": ""}      # nobody is there to answer
calls, real_run = [], tools.run


def _run(ctx, name, args):
    t0 = time.time()
    res = real_run(ctx, name, args)
    calls.append({"name": name, "ok": res.ok, "secs": round(time.time() - t0, 2), "chars": len(res.text)})
    return res


tools.run = _run
started, late = time.time(), []
timer = threading.Timer(job.get("limit", 900), lambda: (late.append(1), s.stop()))
timer.daemon = True
timer.start()
error = ""
for text in job["prompts"]:
    if late:
        break
    s.busy = True
    s.cancel.clear()
    s._run_input(text, [])
    error = next((i["text"] for i in reversed(s.display) if i["kind"] == "error"), "")
    if error:
        break
secs = time.time() - started
timer.cancel()
tools.stop_background()
final = next((i["text"] for i in reversed(s.display) if i["kind"] == "assistant" and i.get("text") and not i.get("sub")), "")
(out / "final.txt").write_text(final, encoding="utf-8")
(out / "system.txt").write_text(s.system, encoding="utf-8")
(out / "transcript.json").write_text(json.dumps([{k: v for k, v in m.items() if k != "_meta"} for m in s.messages], ensure_ascii=False, indent=1), encoding="utf-8")
(out / "display.json").write_text(json.dumps(s.display, ensure_ascii=False), encoding="utf-8")
(out / "metrics.json").write_text(json.dumps({
    "secs": round(secs, 1), "late": bool(late), "error": error[:2000], "steps": len(requests),
    "read": sum(r["read"] or 0 for r in requests), "cached": sum(r["cached"] or 0 for r in requests), "wrote": sum(r["wrote"] or 0 for r in requests),
    "tool_secs": round(sum(c["secs"] for c in calls), 1), "calls": calls, "swaps": len(swaps),
    "stages": [{"roles": i["roles"], "rescue": bool(i.get("text")), "edits": sum(bool(j.get("undo")) for j in s.display[n:])} for n, i in enumerate(s.display) if i["kind"] == "stage"],
    "checks": sum(i.get("name") == "checks" for i in s.display),
    "by": {m: {k: sum(r[k] or 0 for r in requests if r["model"] == m) for k in ("read", "wrote")} for m in {r["model"] for r in requests}}, "requests": requests,
    "notices": [i["text"] for i in s.display if i["kind"] == "notice"]}), encoding="utf-8")
os._exit(0)
