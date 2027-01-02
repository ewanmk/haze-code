import json
from pathlib import Path

PATH = Path("chores.json")


def load() -> dict:
    if not PATH.exists():
        return {"members": [], "tasks": [], "away": []}
    return {"away": [], **json.loads(PATH.read_text(encoding="utf-8"))}


def save(data: dict) -> None:
    PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
