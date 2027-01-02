import json
import os
from pathlib import Path


def data_path() -> Path:
    return Path(os.environ.get("PUNCH_FILE") or "punch.json")


def _read() -> dict:
    path = data_path()
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    return {"entries": data, "rates": {}} if isinstance(data, list) else data


def _write(data: dict) -> None:
    data_path().write_text(json.dumps(data, indent=1), encoding="utf-8")


def load() -> list[dict]:
    return _read()["entries"]


def rates() -> dict[str, str]:
    return _read()["rates"]


def save(entries: list[dict]) -> None:
    _write({**_read(), "entries": entries})


def set_rate(project: str, rate: str) -> None:
    data = _read()
    data["rates"][project] = rate
    _write(data)


def running(entries: list[dict]) -> dict | None:
    return next((e for e in entries if e["end"] is None), None)
