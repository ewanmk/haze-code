import secrets
import time

from . import config

STORE = {}


def create(user, remember=False, now=None):
    now = time.time() if now is None else now
    sid = secrets.token_hex(16)
    STORE[sid] = {"user": user, "created": now, "seen": now, "remember": remember}
    return sid


def lookup(sid, now=None):
    """The user of a live session, or None. Each successful lookup counts as activity."""
    now = time.time() if now is None else now
    s = STORE.get(sid)
    if s is None:
        return None
    limits = config.sessions()
    lifetime = limits["remember"] if s["remember"] else limits["max"]
    if now - s["seen"] > limits["idle"] or now - s["created"] > lifetime:
        del STORE[sid]
        return None
    s["seen"] = now
    return s["user"]
