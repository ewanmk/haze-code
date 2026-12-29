"""Hooks: commands of the user's that run by themselves at set moments while a model works.

They are set up in Settings and kept in HAZE_HOME/hooks.json. Like MCP servers they never come from a project
folder: a downloaded project must not get to run programs.
"""
import json
import os
import re
import threading
import uuid
from pathlib import PurePosixPath

from . import config
from .tools import _glob_regex

_FILE = config.HOME / "hooks.json"
_lock = threading.RLock()
WHEN = ("after-edit", "before-edit", "before-command", "finish")


def configured() -> list[dict]:
    with _lock:
        try:
            found = json.loads(_FILE.read_text(encoding="utf-8"))
            if not isinstance(found, list) or not all(isinstance(h, dict) and h.get("when") in WHEN for h in found):
                raise ValueError("it isn't a list of hooks")
            return found
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as e:            # one of them may be there to block something, so don't go on without
            raise ValueError(f"Your hooks can't be read, and models can't work without knowing them. Fix or delete {_FILE} ({e}).")


def save(h: dict) -> None:
    """Add one, or change the one with the same id."""
    new = {"id": str(h.get("id") or uuid.uuid4().hex[:8]), "when": h.get("when"), "match": str(h.get("match") or "").strip(),
           "command": str(h.get("command") or "").strip(), "root": str(h.get("root") or ""), "on": h.get("on") is not False}
    if new["when"] not in WHEN:
        raise ValueError("unknown kind of hook")
    if not new["command"] and not new["when"].startswith("before"):
        raise ValueError("Type the command it should run.")
    if not new["command"] and not new["match"]:
        raise ValueError("Say what to block, or type a command that decides it.")
    with _lock:
        rows = configured()
        at = next((i for i, r in enumerate(rows) if r.get("id") == new["id"]), len(rows))
        rows[at:at + 1] = [new]
        _write(rows)


def delete(hook_id: str) -> None:
    with _lock:
        _write([h for h in configured() if h.get("id") != hook_id])


def _write(rows):
    tmp = _FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_FILE)


def _folder(p: str) -> str:
    return os.path.normcase(os.path.normpath(p))


def matching(when: str, root: str, path="", command="") -> list[dict]:
    """The hooks for this moment. `path` is relative to the project, or whole if the file is somewhere else."""
    spots = [path.replace("\\", "/")]
    spots += [str(p) for p in PurePosixPath(spots[0]).parents if str(p) != "."]       # naming a folder covers what is in it
    said = " ".join(command.lower().split())

    def fits(h):
        if h["when"] != when or h.get("on") is False or h.get("root") and _folder(h["root"]) != _folder(root):
            return False
        parts = [p.strip() for p in re.split(r",(?![^{]*\})", h.get("match") or "") if p.strip()]       # the comma in *.{js,ts} stays
        if not parts or when == "finish":
            return True
        if when == "before-command":
            return any(" ".join(p.lower().split()) in said for p in parts)
        return any(_glob_regex(p.rstrip("/\\")).fullmatch(s) for p in parts for s in spots)

    return [h for h in configured() if fits(h)]
