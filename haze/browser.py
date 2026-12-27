"""The browser pane, as the model drives it.

The pane is a second web view in Haze Code's window. A request travels server -> page -> window -> pane and back
(ui/browser.js, scripts/window.cs), in the browser's own DevTools protocol. No debugging port is opened, so no
other program can use it. The pane has its own cookies and can't reach Haze Code's own page.
"""
import json
import re
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

from . import config, window
from .bus import bus

_waiting: dict[str, dict] = {}
_lock = threading.Lock()              # one pane: one action at a time


class BrowserError(Exception):
    pass


def available() -> bool:
    return window.is_open()


def reply(rid: str, result=None, error=None) -> None:
    slot = _waiting.get(rid)
    if slot:
        slot.update(result=result, error=error)
        slot["event"].set()


def _ask(what: str, timeout=20.0, **more):
    rid = uuid.uuid4().hex[:10]
    slot = _waiting[rid] = {"event": threading.Event(), "result": None, "error": None}
    try:
        bus.publish("browser", {"id": rid, "do": what, **more})
        if not slot["event"].wait(timeout):
            raise BrowserError("The browser pane didn't answer in time.")
        if slot["error"]:
            raise BrowserError(slot["error"])
        return slot["result"]
    finally:
        del _waiting[rid]


def _cdp(method, timeout=20.0, **params):
    return _ask("cdp", timeout, method=method, params=params) or {}


def _js(code, timeout=20.0):
    r = _cdp("Runtime.evaluate", timeout, expression=code, returnByValue=True, awaitPromise=True, userGesture=True)
    if r.get("exceptionDetails"):
        d = r["exceptionDetails"]
        raise BrowserError("JavaScript error: " + str((d.get("exception") or {}).get("description") or d.get("text"))[:600])
    return (r.get("result") or {}).get("value")


def is_local(url: str) -> bool:
    u = urlparse(url or "")
    return u.scheme == "file" or (u.hostname or "") in ("localhost", "127.0.0.1", "::1") or (u.hostname or "").endswith(".localhost")


def current() -> str:
    try:
        return _ask("where", 5) or ""
    except BrowserError:
        return ""


def address(text: str, root: str) -> str:
    """What was typed, as a URL: a web address, a local server, or a file of the project."""
    t = text.strip().strip('"')
    if re.match(r"https?://", t, re.I):
        url = t
    elif re.match(r"(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(/|$)", t):
        url = "http://" + t
    elif re.match(r":?\d{2,5}(/|$)", t):
        url = "http://localhost:" + t.lstrip(":")
    else:
        p = Path(t.removeprefix("file:///"))
        p = p if p.is_absolute() else Path(root) / p
        if p.is_file():
            return p.resolve().as_uri()
        if not re.match(r"[\w-]+(\.[\w-]+)+", t):
            raise BrowserError(f"{t!r} isn't a web address or a file in the project.")
        url = "https://" + t
    u = urlparse(url)
    if is_local(url) and (u.port or 80) in range(config.PORT, config.PORT + 3):
        raise BrowserError("That's Haze Code itself, which can't be opened in the pane.")
    return url


# Everything a person could click or type into gets a number, which click and type then use.
_READ = r"""(() => {
  const seen = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.opacity !== '0'; };
  const name = e => (e.getAttribute('aria-label') || (e.labels && e.labels[0] && e.labels[0].innerText) || e.innerText || e.placeholder || e.title || e.alt || e.name || e.id || '').trim().replace(/\s+/g, ' ').slice(0, 70);
  const list = window.__haze = [...document.querySelectorAll('a[href],button,input:not([type=hidden]),textarea,select,summary,[role=button],[role=tab],[role=link],[role=checkbox],[role=menuitem],[contenteditable=true],[onclick]')].filter(seen).slice(0, 120);
  const rows = list.map((e, i) => { const t = e.tagName.toLowerCase(), v = 'value' in e && t !== 'button' && e.type !== 'password' ? ' = ' + JSON.stringify(String(e.type === 'checkbox' || e.type === 'radio' ? e.checked : e.value).slice(0, 60)) : '';
    return `[${i + 1}] ${e.getAttribute('role') || (t === 'a' ? 'link' : t === 'input' ? e.type : t)} "${name(e)}"${v}${e.disabled ? ' (disabled)' : ''}`; });
  return { url: location.href, title: document.title, text: document.body ? document.body.innerText.replace(/\n{3,}/g, '\n\n') : '', rows,
    at: Math.round(scrollY), height: document.documentElement.scrollHeight, view: innerHeight };
})()"""


def _settle(limit=12.0):
    """Wait until the page has loaded and stopped changing for a moment."""
    end, last, same = time.time() + limit, None, 0
    while time.time() < end:
        try:
            now = _js("document.readyState + '|' + document.getElementsByTagName('*').length", 8)
        except BrowserError:
            now = None                      # between two pages
        same = same + 1 if now and now == last and now.startswith("complete") else 0
        if same >= 2:
            return
        last = now
        time.sleep(0.2)


def read(limit=5000) -> str:
    p = _js(_READ)
    text = p["text"]
    more = f"\n[... {len(text) - limit:,} more characters]" if len(text) > limit else ""
    errors = [x for x in console() if x["level"] == "error"][-4:]
    return (f"{p['title']}\n{p['url']}  (scrolled {p['at']} of {max(0, p['height'] - p['view'])} px)\n\n{text[:limit]}{more}\n\n"
            "Click or type with these numbers:\n" + ("\n".join(p["rows"]) or "(nothing to click)")
            + ("\n\nErrors in the console:\n" + "\n".join(x["text"][:300] for x in errors) if errors else ""))


def console() -> list[dict]:
    return _ask("log", 5) or []


def open_page(text: str, root: str) -> str:
    url = address(text, root)
    _ask("show", 15)
    r = _cdp("Page.navigate", 40, url=url)
    if r.get("errorText"):
        hint = " Is the server running?" if is_local(url) else ""
        raise BrowserError(f"{url} didn't open ({r['errorText']}).{hint}")
    _settle()
    return read()


def _spot(ref) -> dict:
    p = _js("""(() => { const e = (window.__haze || [])[%d]; if (!e || !e.isConnected) return null;
        e.scrollIntoView({ block: 'center', behavior: 'instant' }); const r = e.getBoundingClientRect();
        return { x: r.x + r.width / 2, y: r.y + r.height / 2, tag: e.tagName, type: e.type || '' }; })()""" % (int(ref) - 1))
    if not p:
        raise BrowserError(f"There's no [{ref}] on the page now. Use action=read to get fresh numbers.")
    return p


def click(ref) -> str:
    _ask("show", 15)
    p = _spot(ref)
    for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
        _cdp("Input.dispatchMouseEvent", type=kind, x=p["x"], y=p["y"], button="none" if kind == "mouseMoved" else "left", clickCount=1)
    time.sleep(0.15)
    _settle(8)
    return read(2500)


def type_text(ref, text: str, enter=False) -> str:
    _ask("show", 15)
    p = _spot(ref)
    if p["type"] == "password":
        raise BrowserError("Passwords are for the user to type. Ask them to fill it in, in the pane.")
    if p["tag"] == "SELECT":
        ok = _js("""(() => { const e = window.__haze[%d], w = %s.toLowerCase(), o = [...e.options].find(o => o.text.toLowerCase().includes(w) || o.value.toLowerCase() === w);
            if (!o) return false; e.value = o.value; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); return true; })()"""
                 % (int(ref) - 1, json.dumps(text)))
        if not ok:
            raise BrowserError(f"That list has no option {text!r}.")
    else:
        _js("(() => { const e = window.__haze[%d]; e.focus(); if (e.select) e.select(); else getSelection().selectAllChildren(e); })()" % (int(ref) - 1))
        _cdp("Input.insertText", text=text)
    if enter:
        key("Enter")
    _settle(6)
    return read(2500)


_KEYS = {"Enter": 13, "Tab": 9, "Escape": 27, "Backspace": 8, "Delete": 46, "ArrowUp": 38, "ArrowDown": 40, "ArrowLeft": 37, "ArrowRight": 39,
         "Home": 36, "End": 35, "PageUp": 33, "PageDown": 34, "Space": 32}


def key(name: str) -> None:
    if len(name) != 1 and name not in _KEYS:
        raise BrowserError(f"Unknown key {name!r}. Use one character or: {', '.join(_KEYS)}.")
    text = {"Enter": "\r", "Space": " "}.get(name, name if len(name) == 1 else "")
    base = {"key": " " if name == "Space" else name, "code": name if len(name) > 1 else "Key" + name.upper(),
            "windowsVirtualKeyCode": _KEYS.get(name) or ord(name.upper())}
    _cdp("Input.dispatchKeyEvent", type="keyDown" if text else "rawKeyDown", **base, **({"text": text} if text else {}))
    _cdp("Input.dispatchKeyEvent", type="keyUp", **base)


def screenshot() -> str:
    _ask("show", 15)
    return "data:image/jpeg;base64," + _cdp("Page.captureScreenshot", 30, format="jpeg", quality=80)["data"]


def run_js(code: str) -> str:
    value = _js(code, 30)
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
