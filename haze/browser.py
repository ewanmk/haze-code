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


def _js(code, timeout=20.0, **more):
    r = _cdp("Runtime.evaluate", timeout, expression=code, **{"returnByValue": True, "awaitPromise": True, "userGesture": True, **more})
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
_READ = r"""(() => { HELPERS
  const seen = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.opacity !== '0'; };
  const name = e => (e.getAttribute('aria-label') || (e.labels && e.labels[0] && e.labels[0].innerText) || e.innerText || e.placeholder || e.title || e.alt || e.name || e.id || '').trim().replace(/\s+/g, ' ').slice(0, 70);
  const list = window.__haze = [...document.querySelectorAll('a[href],button,input:not([type=hidden]),textarea,select,summary,[role=button],[role=tab],[role=link],[role=checkbox],[role=menuitem],[contenteditable=true],[onclick]')].filter(seen);
  const all = list.length, off = e => { const r = e.getBoundingClientRect(); return r.bottom < 0 ? -r.bottom : Math.max(0, r.top - innerHeight); };
  if (all > 120) list.splice(0, all, ...list.map((e, i) => [off(e), i, e]).sort((a, b) => a[0] - b[0] || a[1] - b[1]).slice(0, 120).sort((a, b) => a[1] - b[1]).map(x => x[2]));
  const rows = list.map((e, i) => { const t = e.tagName.toLowerCase(), v = 'value' in e && t !== 'button' && e.type !== 'password' ? ' = ' + JSON.stringify(String(e.type === 'checkbox' || e.type === 'radio' ? e.checked : e.value).slice(0, 60)) : '';
    return `[${i + 1}] ${e.getAttribute('role') || (t === 'a' ? 'link' : t === 'input' ? e.type : t)} "${name(e)}"${v}${e.disabled ? ' (disabled)' : ''}`; });
  if (all > 120) rows.push(`[${all - 120} more further away from what is in view. Scroll there to get their numbers]`);
  const box = scroller(), text = !document.body ? '' : IN_VIEW ? inView() : document.body.innerText;
  return { url: location.href, title: document.title, text: text.replace(/\n{3,}/g, '\n\n'), rows, at: Math.round(box.scrollTop), end: Math.round(box.scrollHeight - box.clientHeight) };
})()"""

# What scrolls: the page, or the part of it that has its own scrollbar in the middle of the view.
_SCROLLER = r"""const scroller = from => {
    for (let e = from || document.elementFromPoint(innerWidth / 2, innerHeight / 2); e && e !== document.body; e = e.parentElement)
      if (e.scrollHeight > e.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(e).overflowY)) return e;
    return document.scrollingElement || document.documentElement; };"""

# The text a person would see without scrolling, one line per block.
_IN_VIEW = r"""const inView = () => { const out = [], walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), range = document.createRange(); let last = null;
    while (walk.nextNode()) { const n = walk.currentNode, t = n.data.replace(/\s+/g, ' '); let e = n.parentElement;
      if (!t.trim() || /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE)$/.test(e.tagName) || !e.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
      range.selectNodeContents(n); const r = range.getBoundingClientRect();
      if (!r.width || r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > innerWidth) continue;
      while (e.parentElement && getComputedStyle(e).display.startsWith('inline')) e = e.parentElement;
      if (e === last) out[out.length - 1] += t; else out.push(t); last = e; }
    return out.map(t => t.trim()).join('\n'); };"""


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


def read(limit=5000, in_view=False) -> str:
    p = _js(_READ.replace("HELPERS", _SCROLLER + _IN_VIEW).replace("IN_VIEW", str(in_view).lower()))
    text = p["text"]
    more = f"\n[... {len(text) - limit:,} more characters]" if len(text) > limit else ""
    errors = [x for x in console() if x["level"] == "error"][-4:]
    return (f"{p['title']}\n{p['url']}  (scrolled {p['at']} of {max(0, p['end'])} px)\n\n{'In view now:' + chr(10) if in_view else ''}{text[:limit]}{more}\n\n"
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


def _mouse(kind: str, at: dict, **more) -> None:
    _cdp("Input.dispatchMouseEvent", type=kind, x=at["x"], y=at["y"], **more)


def click(ref) -> str:
    _ask("show", 15)
    p = _spot(ref)
    _mouse("mouseMoved", p)
    for kind in ("mousePressed", "mouseReleased"):
        _mouse(kind, p, button="left", clickCount=1)
    time.sleep(0.15)
    _settle(8)
    return read(2500)


def hover(ref) -> str:
    _ask("show", 15)
    _mouse("mouseMoved", _spot(ref))
    time.sleep(0.4)                                 # menus and tooltips often fade in
    return read(2500)


def scroll(where="", ref=None) -> str:
    """Scroll the page with the mouse wheel, so that effects tied to scrolling run as they do for a person."""
    _ask("show", 15)
    where = (where or ("" if ref else "down")).strip().lower()
    if where not in ("", "down", "up", "top", "bottom"):
        raise BrowserError("Scroll down, up, top or bottom, or give the ref of something to scroll to.")
    if ref:
        _spot(ref)
    box = "(() => { %s const b = scroller(%s); %%s return b.scrollTop; })()" % (_SCROLLER, f"window.__haze[{int(ref) - 1}]" if ref else "")
    if where in ("top", "bottom"):
        _js(box % f"b.scrollTo({{ top: {'0' if where == 'top' else 'b.scrollHeight'}, behavior: 'instant' }});")
    elif where:
        before, view = _js(box % ""), _js("({ x: innerWidth / 2, y: innerHeight / 2, h: innerHeight })")
        by = round(view["h"] * 0.8) * (1 if where == "down" else -1)
        _mouse("mouseWheel", view, deltaX=0, deltaY=by)
        for _ in range(4):
            time.sleep(0.1)
            if _js(box % "") != before:
                break
        else:                                       # the wheel didn't move it: some boxes only scroll by script
            _js(box % f"b.scrollBy({{ top: {by}, behavior: 'instant' }});")
    last, same, end = None, 0, time.time() + 3
    while same < 2 and time.time() < end:           # smooth scrolling takes a moment
        now = _js(box % "")
        last, same = now, same + 1 if now == last else 0
        time.sleep(0.1)
    return read(3000, in_view=True)


def wait_for(text: str, seconds=20) -> str:
    if not text:
        raise BrowserError("Say which text to wait for.")
    end = time.time() + seconds
    while time.time() < end:
        try:
            if _js("!!document.body && document.body.innerText.toLowerCase().includes(%s)" % json.dumps(text.lower()), 8):
                return read(2500)
        except BrowserError:
            pass                                    # between two pages
        time.sleep(0.25)
    raise BrowserError(f"{text!r} didn't show up within {seconds} seconds. Use action=read to see what is there.")


def go(where: str) -> str:
    _ask("show", 15)
    if where == "reload":
        _cdp("Page.reload")
    else:
        h = _cdp("Page.getNavigationHistory")
        to = h["currentIndex"] + (1 if where == "forward" else -1)
        if not 0 <= to < len(h["entries"]) or h["entries"][to]["url"] == "about:blank":
            raise BrowserError(f"There's no page to go {where} to.")
        _cdp("Page.navigateToHistoryEntry", entryId=h["entries"][to]["id"])
    time.sleep(0.3)
    _settle()
    return read()


_SIZES = {"phone": (390, 844), "tablet": (820, 1180), "laptop": (1366, 768), "desktop": (1920, 1080)}
_sized = False


def size(text: str) -> str:
    """Lay the page out as on a screen of another size."""
    global _sized
    want = (text or "").strip().lower()
    m = re.fullmatch(r"(\d{3,4})\s*[x\u00d7]\s*(\d{3,4})", want)
    if want in ("normal", "reset", ""):
        _cdp("Emulation.clearDeviceMetricsOverride", 5)
        _sized = False
    elif m or want in _SIZES:
        w, h = map(int, m.groups()) if m else _SIZES[want]
        _ask("show", 15)
        _cdp("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=0, mobile=w < 900)
        _sized = True
    else:
        raise BrowserError(f"Give a size such as 390x844, or one of: {', '.join(_SIZES)}, normal.")
    time.sleep(0.3)
    _settle(5)
    now = _js("({ w: innerWidth, h: innerHeight })")
    odd = " A phone lays this page out that wide because it has no <meta name=viewport> tag." if _sized and w < 900 and now["w"] > w else ""
    return f"The page is now {now['w']} x {now['h']} px.{odd} It goes back to normal at the end of your turn.\n\n" + read(2500)


def finish() -> None:
    """The model's turn is over: the pane belongs to the user again."""
    if _sized:
        try:
            size("normal")
        except BrowserError:
            pass


def network() -> str:
    """What the page has loaded, taken from the browser's own timing list: failures first, then the page's own requests."""
    rows = _js("""[...performance.getEntriesByType('navigation'), ...performance.getEntriesByType('resource')].map(e => ({ url: e.name.slice(0, 200),
        kind: { xmlhttprequest: 'xhr', navigation: 'page' }[e.initiatorType] || e.initiatorType, status: e.responseStatus || 0, ms: Math.round(e.duration), kb: Math.round(e.encodedBodySize / 1024) }))""")
    rows.sort(key=lambda r: (r["status"] < 400, r["kind"] not in ("fetch", "xhr", "page")))
    out = [f"{r['status'] or '?'}  {r['kind']}  {r['url']}  {r['ms']} ms, {r['kb']} KB" for r in rows]
    return (f"{len(rows)} requests since the page opened, failed ones first, then the page's own calls.\n" + "\n".join(out[:80])
            + (f"\n[{len(out) - 80} more]" if len(out) > 80 else "")
            + ("\n? means that the browser doesn't tell: another website's file, or no answer at all, which the console then shows as an error."
               if any(not r["status"] for r in rows) else ""))


def _attach(ref, path: str, root: str) -> None:
    """Put a file of the project into a file field."""
    p = (Path(root) / path.strip().strip('"')).resolve()
    if not p.is_relative_to(Path(root).resolve()) or not p.is_file():
        raise BrowserError("That's a file field. Give the path of a file in the project.")
    r = _cdp("Runtime.evaluate", expression=f"window.__haze[{int(ref) - 1}]")
    _cdp("DOM.setFileInputFiles", files=[str(p)], objectId=r["result"]["objectId"])


def type_text(ref, text: str, enter=False, root="") -> str:
    _ask("show", 15)
    p = _spot(ref)
    if p["type"] == "password":
        raise BrowserError("Passwords are for the user to type. Ask them to fill it in, in the pane.")
    if p["type"] == "file":
        _attach(ref, text, root)
    elif p["tag"] == "SELECT":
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
    try:
        value = _js(code, 30)
    except BrowserError as e:                       # neither got as far as running, so trying again does nothing twice
        if "SyntaxError: await is only valid" in str(e):
            value = _js(code, 30, replMode=True)
        elif "SyntaxError: Illegal return" in str(e):
            value = _js(f"(async () => {{ {code}\n}})()", 30)
        else:
            raise
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
