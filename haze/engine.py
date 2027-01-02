"""Inference backend: runs llama.cpp's llama-server directly (no Ollama layer).

Why llama-server and not Ollama on this PC: the 35B and 80B models are mixture-of-
experts and bigger than 12 GB of VRAM. llama-server can keep their experts in pinned RAM
and cache the busiest ones on the GPU (--moe-cache-fit), and it can speculate with a
model's own MTP head. Ollama wraps the same engine without exposing those controls.

The one rule behind every setting here: never fill the GPU. Windows quietly moves whatever
doesn't fit into system RAM, and a model that spills runs 5 to 50 times slower. Measure any
change with scripts/bench.py.
"""
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import zipfile
from collections import deque
from pathlib import Path

from . import basalt, config, library, sysinfo
from .library import downloads, get_model

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
API_KEY = secrets.token_urlsafe(18)   # llama-server allows any origin, so require a key
SERVER_EXE = config.BIN / ("llama-server.exe" if os.name == "nt" else "llama-server")


SPARE_MIB = 900      # GPU memory left over so other apps can grow a little without causing a spill


_others = {"mib": 0}     # GPU memory other apps held when the model loaded


def gpu_live() -> list[dict]:
    """The graphics cards right now. Remembers what other apps hold, for the status."""
    gpus = sysinfo.gpu_live()
    _others["mib"] = gpus[0]["used"] if gpus else 0
    return gpus


def gpu_margin() -> int:
    """--fit-target for right now, in MiB.

    On Windows llama.cpp can't see other apps' GPU memory: it reports the same free amount whether
    a game is open or not. The driver knows the real figure, so the difference goes into the margin.
    """
    gpus = gpu_live()
    try:
        out = subprocess.run([str(SERVER_EXE), "--list-devices"], capture_output=True, text=True, timeout=20,
                             creationflags=NO_WINDOW)
        claimed = int(re.search(r"CUDA0:.*?(\d+) MiB free", out.stdout + out.stderr).group(1))
        return max(256, claimed - gpus[0]["free"] + SPARE_MIB)
    except (OSError, subprocess.SubprocessError, AttributeError, IndexError):
        return 2500


def slot_count(m: dict) -> int:
    """MoE models get a second slot, so sub-agents and summaries don't evict the main chat's prompt cache."""
    return int(m.get("slots", 2 if m.get("kind") == "moe" else 1))


def is_qwen4(m: dict) -> bool:
    return "qwen4" in Path(m.get("path") or "").name.lower()


def is_glimmer(m: dict) -> bool:
    return "glimmer" in Path(m.get("path") or "").name.lower()


def _pid_alive(pid: int) -> bool:
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True, creationflags=NO_WINDOW)
    return "llama-server" in out.stdout.lower() or "basalt" in out.stdout.lower()


def _kill(pid: int) -> None:
    """End a server and what it started (Basalt is a few processes)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, creationflags=NO_WINDOW)


SMALLER = (49152, 32768, 24576)      # contexts to fall back to when other programs leave Basalt too little of the card


class Server:
    """One llama-server process, or Basalt for the models made for it."""

    def __init__(self, name: str, port: int):
        self.name = name
        self.port = port
        self.proc: subprocess.Popen | None = None
        self.model: dict | None = None
        self.state = "idle"          # idle | loading | ready | error
        self.error = ""
        self.notes: list[str] = []
        self.ctx = 0                 # the context it really got
        self.started = 0.0
        self.log_path = config.LOGS / f"llama-{name}.log"
        self.pid_file = config.HOME / f"llama-{name}.pid"
        self.lock = threading.RLock()
        self.listeners = []
        self.last_used = time.time()

    # ---- status -------------------------------------------------------
    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def aux_slot(self) -> int:
        """Slot for side requests (sub-agents, summaries, image descriptions)."""
        return 1 if slot_count(self.model or {}) > 1 else 0

    def status(self) -> dict:
        return {
            "state": self.state, "model": self.model["id"] if self.model else None, "others_mib": _others["mib"],
            "name": self.model["name"] if self.model else None, "error": self.error,
            "notes": self.notes, "elapsed": round(time.time() - self.started) if self.started else 0,
            "ctx": self.ctx or self.model.get("ctx") if self.model else 0,
            "vision": bool(self.model and self.model.get("vision") and self.model.get("mmproj_path")),
        }

    def _emit(self):
        for fn in list(self.listeners):
            try:
                fn(self.status())
            except Exception:
                pass

    def log_tail(self, n=40) -> str:
        try:
            with open(self.log_path, encoding="utf-8", errors="replace") as f:
                return "".join(deque((line for line in f if line.strip()), n))         # Basalt writes many empty ones
        except OSError:
            return ""

    # ---- launch -------------------------------------------------------
    def build_args(self, m: dict, eye=False, tuned=True) -> list[str]:
        """tuned=False leaves out the options that a model or driver might refuse to start with."""
        if basalt.runs(m):
            gpu_live()                          # Basalt asks the driver itself, so it already sees what other apps hold
            return basalt.command(m, self.port, API_KEY, SPARE_MIB, slot_count(m))
        cores = sysinfo.physical_cores()
        slots = 1 if eye else slot_count(m)
        ctx = 8192 if eye else m["ctx"] + (16384 if slots > 1 else 0)
        a = [str(SERVER_EXE), "-m", m["path"], "--host", "127.0.0.1", "--port", str(self.port),
             "--jinja", "-c", str(ctx), "-np", str(slots), "-t", str(cores),
             "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0",
             "--reasoning-format", "deepseek", "--api-key", API_KEY]
        # Qwen's own template (Apache 2.0). The one inside some Qwen4 files is a cut-down copy: it lost line breaks the model
        # was trained with, can't turn thinking off, and leaves out what the model thought before.
        a += ["--chat-template-file", str(config.DATA / "qwen4.jinja")] if is_qwen4(m) else ["--no-reasoning-preserve"]
        if slots > 1:
            a += ["--kv-unified"]
        if eye:
            a += ["-ngl", "0", "--no-mmproj-offload", "--fit", "off"]
        else:
            a += ["--fit-target", str(gpu_margin() + m.get("extra_margin", 0))]
            if tuned:
                # both keep the CPU part in pinned RAM: loads several times faster, and the GPU reads it faster
                a += ["--moe-cache-fit"] if m.get("kind") == "moe" else ["--load-mode", "none"]
                a += m.get("args", [])
        if m.get("mmproj_path") and Path(m["mmproj_path"]).is_file():
            a += ["--mmproj", m["mmproj_path"]]
            if m.get("mmproj_cpu") and not eye:
                # on a 12 GB card, projector + MTP draft on the GPU spills into shared RAM (~5 tok/s)
                a += ["--no-mmproj-offload"]
        if tuned and m.get("mtp") and not eye:
            a += ["--spec-type", "draft-mtp", "--spec-draft-n-max", str(m.get("draft", 2))]
        return a

    def _kill_stale(self):
        try:
            pid = int(self.pid_file.read_text())
            if _pid_alive(pid):
                _kill(pid)
                time.sleep(1.0)
        except Exception:
            pass

    def load(self, model_id: str, eye=False, wait=False):
        m = get_model(model_id)
        if not m:
            raise ValueError(f"unknown model {model_id}")
        if not m["downloaded"]:
            raise ValueError(f"{m['name']} is not downloaded yet")
        if basalt.runs(m) and not basalt.supported():
            raise ValueError(f"{m['name']} needs an NVIDIA RTX 50 card.")
        if not SERVER_EXE.is_file() or basalt.runs(m) and not basalt.ready():             # Basalt uses a library of llama.cpp's download
            raise ValueError("The engine that runs this model isn't installed yet. Install it under Settings, Models.")
        with self.lock:
            if self.model and self.model["id"] == model_id and self.state in ("loading", "ready"):
                return
            self.unload()
            self.model, self.state, self.error, self.notes, self.ctx = m, "loading", "", [], 0
            self.started = time.time()
        self._emit()
        t = threading.Thread(target=self._boot, args=(m, eye), daemon=True)
        t.start()
        if wait:
            t.join()

    def _boot(self, m, eye):
        self._kill_stale()
        fast = basalt.runs(m)
        tries = [(True, n) for n in (m["ctx"], *(n for n in SMALLER if n < m["ctx"]))] if fast else [(True, m["ctx"]), (False, m["ctx"])]
        for tuned, ctx in tries:
            args = self.build_args({**m, "ctx": ctx}, eye=eye, tuned=tuned)
            with open(self.log_path, "w", encoding="utf-8") as log:
                log.write("> " + " ".join(args).replace(API_KEY, "***") + "\n\n")
                log.flush()
                proc = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT,
                                        creationflags=NO_WINDOW, cwd=str(basalt.FOLDER if fast else config.BIN),
                                        env=basalt.environment() if fast else None)
            with self.lock:
                if self.model is not m:   # superseded while starting
                    _kill(proc.pid)
                    proc.kill()
                    return
                self.proc = proc
            self.pid_file.write_text(str(proc.pid))
            ok = self._wait_ready(proc)
            if ok:
                with self.lock:
                    if self.model is m:
                        self.state, self.ctx = "ready", 0 if eye else ctx
                        self.last_used = time.time()
                self._emit()
                return
            if self.proc is not proc:   # unloaded on purpose
                return
            tail = self.log_tail(25)
            if tuned and not eye and not fast:
                self.notes.append("The fast settings failed to start, so this model is running in a slower safe mode.")
                continue
            if fast and "Lower --max-context" in tail and ctx != tries[-1][1]:
                continue
            with self.lock:
                self.state, self.error = "error", tail[-1500:] or "llama-server exited"
                self.proc = None
            self._emit()
            return

    def _wait_ready(self, proc, timeout=900) -> bool:
        t0 = time.time()
        last_emit = 0
        while time.time() - t0 < timeout:
            if proc.poll() is not None:
                return False
            try:
                req = urllib.request.Request(self.url + "/health", headers={"Authorization": "Bearer " + API_KEY})
                with urllib.request.urlopen(req, timeout=2) as r:
                    if r.status == 200 and json.loads(r.read() or b"{}").get("loaded", True):      # Basalt answers before it is done
                        return True
            except urllib.error.HTTPError:
                pass
            except Exception:
                pass
            if time.time() - last_emit > 2:
                self._emit()
                last_emit = time.time()
            time.sleep(0.5)
        _kill(proc.pid)
        proc.kill()
        return False

    def unload(self):
        with self.lock:
            p, self.proc = self.proc, None
            self.state, self.model, self.started = "idle", None, 0.0
        if p and p.poll() is None:
            if p.args[0] == str(basalt.EXE):
                _kill(p.pid)
            p.terminate()
            try:
                p.wait(10)
            except Exception:
                p.kill()
        try:
            self.pid_file.unlink()
        except OSError:
            pass
        self._emit()

    def ensure_ready(self, timeout=900, cancel: threading.Event | None = None) -> bool:
        t0 = time.time()
        while time.time() - t0 < timeout and not (cancel and cancel.is_set()):
            if self.state == "ready":
                self.last_used = time.time()
                return True
            if self.state in ("idle", "error"):
                return False
            time.sleep(0.25)
        return False


# ---------------------------------------------------------------------------
# Installing llama.cpp itself, from its official releases

BUILD = "b13580"           # the build Haze Code was tuned and tested with
RELEASE = f"https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/{BUILD}"


def engine_files() -> list[str]:
    """NVIDIA cards get the CUDA version. Everything else gets Vulkan, which also runs on the CPU alone."""
    if sysinfo.gpu_live():
        return [f"llama-{BUILD}-bin-win-cuda-13.5-x64.zip", "cudart-llama-bin-win-cuda-13.5-x64.zip"]
    return [f"llama-{BUILD}-bin-win-vulkan-x64.zip"]


def _install(job):
    with urllib.request.urlopen(urllib.request.Request(RELEASE, headers=library.UA), timeout=30) as r:
        assets = {a["name"]: a for a in json.loads(r.read())["assets"]}
    want = [assets[n] for n in engine_files()]
    job["total"] = sum(a["size"] for a in want)
    folder, fresh = config.HOME / "dl", config.HOME / "bin.new"
    shutil.rmtree(fresh, ignore_errors=True)
    for a in want:
        dest = folder / a["name"]
        if not library.fetch(a["browser_download_url"], dest, job, lambda: downloads.tell(ENGINE)):
            return
        with open(dest, "rb") as f:
            if a.get("digest") and hashlib.file_digest(f, "sha256").hexdigest() != a["digest"].removeprefix("sha256:"):
                f.close()
                dest.unlink()
                raise OSError("The download was damaged. Try again.")
        with zipfile.ZipFile(dest) as z:
            z.extractall(fresh)
        dest.unlink()
    for f in fresh.iterdir():
        f.replace(config.BIN / f.name)
    fresh.rmdir()


ENGINE = "engine"          # its name among the downloads


def install():
    main.unload()
    downloads.run(ENGINE, _install)


main = Server("main", config.LLAMA_PORT)
eye = Server("eye", config.EYE_PORT)


def _eye_reaper():
    while True:
        time.sleep(30)
        if eye.state == "ready" and time.time() - eye.last_used > 300:
            eye.unload()


threading.Thread(target=_eye_reaper, daemon=True).start()


def shutdown():
    main.unload()
    eye.unload()
