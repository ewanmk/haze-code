"""API keys, encrypted by Windows for this user account (DPAPI). Copied to another PC, the file is useless.

Keys go from the settings page to here to the provider's own address. They are never sent back to the page.
"""
import base64
import ctypes
import json
import threading
from ctypes import wintypes

from . import config

_FILE = config.HOME / "keys.json"
_lock = threading.Lock()


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _crypt(name: str, raw: bytes) -> bytes:
    fn = getattr(ctypes.WinDLL("crypt32", use_last_error=True), name)
    src, out = _Blob(len(raw), ctypes.create_string_buffer(raw, len(raw))), _Blob()
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):       # 1: never show a window
        raise OSError("Windows couldn't unlock the saved API key. Enter it again in Settings.")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        free = ctypes.WinDLL("kernel32").LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(ctypes.cast(out.data, ctypes.c_void_p))


def _load() -> dict:
    try:
        return json.loads(_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(name: str, key: str) -> None:
    with _lock:
        d = _load()
        if key:
            d[name] = base64.b64encode(_crypt("CryptProtectData", key.encode())).decode()
        else:
            d.pop(name, None)
        _FILE.write_text(json.dumps(d, indent=1), encoding="utf-8")


def get(name: str) -> str:
    v = _load().get(name)
    return _crypt("CryptUnprotectData", base64.b64decode(v)).decode() if v else ""


def names() -> set:
    return set(_load())
