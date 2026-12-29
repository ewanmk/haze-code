"""Paths and persisted settings.

Big files (llama.cpp, models, sessions) live in HAZE_HOME, outside OneDrive and
outside AppData (the desktop sandbox virtualizes AppData writes).
"""
import json
import os
import threading
from pathlib import Path

VERSION = "1.6.0"

PROJECT = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("HAZE_HOME", Path.home() / "Haze Code"))
BIN = HOME / "bin"
MODELS = HOME / "models"
SESSIONS = HOME / "sessions"
CACHE = HOME / "cache"
LOGS = HOME / "logs"
UNDO = HOME / "undo"
SKILLS = HOME / "skills"
UI = PROJECT / "ui"
DATA = PROJECT / "haze" / "data"

PORT = int(os.environ.get("HAZE_PORT", "7870"))
LLAMA_PORT = PORT + 1      # main model
EYE_PORT = PORT + 2        # vision helper (only when the main model can't see)

for p in (HOME, BIN, MODELS, SESSIONS, CACHE, LOGS, UNDO, SKILLS):
    p.mkdir(parents=True, exist_ok=True)

_DEFAULTS = {
    "model": "",              # empty until the user adds one
    "mode": "ask",            # plan | ask | auto-edit | bypass
    "think": True,
    "effort": "medium",       # low | medium | high | max
    "recent_dirs": [],
    "max_steps": 60,
    "system_prompt": "",      # the user's own version; empty means the built-in one
    "instructions": "",       # added to every session, whichever system prompt is used
    "mcp_off": [],            # MCP servers and skills that are switched off
    "skills_off": [],
    "motion": True,           # moving glows and flames
    "theme": "dark",
    "font": "dyslexic",
    "scale": 100,             # size of the whole window's content, in percent
    "personality": "default", # how the agent talks: see agent.PERSONALITY
}
_lock = threading.Lock()
_FILE = HOME / "settings.json"


def load_settings() -> dict:
    try:
        data = json.loads(_FILE.read_text(encoding="utf-8"))
    except Exception:
        data = {}
    return {**_DEFAULTS, **data}


def save_settings(**changes) -> dict:
    with _lock:
        s = load_settings()
        s.update(changes)
        _FILE.write_text(json.dumps(s, indent=2), encoding="utf-8")
        return s


def remember_dir(path: str) -> None:
    s = load_settings()
    dirs = [d for d in s.get("recent_dirs", []) if d.lower() != path.lower()]
    save_settings(recent_dirs=([path] + dirs)[:8])
