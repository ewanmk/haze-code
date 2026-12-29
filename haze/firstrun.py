"""Downloads the models that were ticked in the installer.

The installer only writes their ids into a file. Downloading here instead means progress in the app, and that closing
it is just a pause: what isn't finished stays in the file and carries on at the next start.
"""
import json
import threading
import time

from . import config, engine, library

_FILE = config.HOME / "setup-models.txt"
_lock = threading.Lock()
TRIES, PAUSE = 5, 20                 # a long download outlives a few dropped connections


def recommended() -> list[dict]:
    return json.loads((config.DATA / "recommended.json").read_text(encoding="utf-8"))


def wanted() -> list[str]:
    """Ids still to download, smallest model first, so there is something to work with soon."""
    try:
        ids = set(_FILE.read_text(encoding="utf-8-sig").split())
    except (OSError, ValueError):
        return []
    return [r["id"] for r in recommended() if r["id"] in ids]


def drop(model_id: str) -> None:
    with _lock:
        rest = [i for i in wanted() if i != model_id]
        if rest:
            _FILE.write_text("\n".join(rest), encoding="utf-8")
        else:
            _FILE.unlink(missing_ok=True)


def _finish(key: str, start) -> str:
    """Start a download and wait for it. Returns how it ended; "" if there was nothing to do."""
    state = ""
    for n in range(TRIES):
        if n:
            time.sleep(PAUSE)
        if library.downloads.jobs.get(key, {}).get("state") != "running":
            library.downloads.jobs.pop(key, None)                                    # how an earlier try ended
        start()
        while (state := library.downloads.jobs.get(key, {}).get("state", "")) == "running":
            time.sleep(0.2)
        if state != "error":
            break
    return state


def _work(ids: list[str]) -> None:
    if not engine.SERVER_EXE.is_file():
        _finish(engine.ENGINE, engine.install)
    for i in ids:
        if i in wanted() and _finish(i, lambda: library.downloads.start(i)) != "error":      # finished, cancelled, or already here
            drop(i)


def start() -> threading.Thread | None:
    ids = wanted()
    if not ids:
        _FILE.unlink(missing_ok=True)
        return None
    for r in recommended():
        if r["id"] in ids and not library.get_model(r["id"]):
            library.put(r)
    t = threading.Thread(target=_work, args=(ids,), daemon=True)
    t.start()
    return t
