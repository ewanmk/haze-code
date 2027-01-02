import json
import os
from pathlib import Path


def data_path() -> Path:
    return Path(os.environ.get("PUNCH_FILE") or "punch.json")


def load() -> list[dict]:
    """The file is a list of entries: {project, start, end, note}. A running timer has end = null."""
    path = data_path()
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def save(entries: list[dict]) -> None:
    data_path().write_text(json.dumps(entries, indent=1), encoding="utf-8")


def running(entries: list[dict]) -> dict | None:
    return next((e for e in entries if e["end"] is None), None)
