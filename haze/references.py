"""Reference library with progressive disclosure.

Each call returns one level of the tree, so the model only ever holds the slice it
asked for:  ""  ->  "ui" | "effects"  ->  "effects/scroll"  ->  "effects/scroll/parallax-hero".
A free-text `query` searches every level and returns paths, not content.
"""
import json
import re
import time

from . import config, web

_DATA = None
_CACHE = config.CACHE / "refs"
_CACHE.mkdir(parents=True, exist_ok=True)


def data() -> dict:
    global _DATA
    if _DATA is None:
        _DATA = json.loads((config.DATA / "references.json").read_text(encoding="utf-8"))
    return _DATA


def lookup(path: str = "", query: str = "") -> str:
    if query and not path:
        return search(query)
    parts = [p for p in re.split(r"[/\s]+", (path or "").strip().strip("/").lower()) if p]
    d = data()
    if not parts:
        return ("Reference library. Drill down one level at a time with reference(path=...); "
                "take the narrowest path you need.\n"
                f"  ui       {d['ui']['title']} ({len(d['ui']['entries'])} sources)\n"
                f"  effects  {d['effects']['title']} ({len(d['effects']['groups'])} groups)\n"
                "Or reference(query='words describing what you want') to find a path.")
    top = parts[0]
    if top == "ui":
        ui = d["ui"]
        if len(parts) == 1:
            lines = [f"ui: {ui['title']}", f"How to choose: {ui['choose']}", ""]
            for k, e in ui["entries"].items():
                lines.append(f"  ui/{k:<13} {e['site']}: {e['best_for']}")
            return "\n".join(lines)
        e = ui["entries"].get(parts[1])
        if not e:
            return _nope(path, [f"ui/{k}" for k in ui["entries"]])
        return (f"{e['site']}  {e['url']}\nHas: {e['has']}\nBest for: {e['best_for']}\n"
                f"Look things up: {e['lookup']}\nAccess: {e['access']}")
    if top == "effects":
        fx = d["effects"]
        groups = fx["groups"]
        if len(parts) == 1:
            lines = [f"effects: {fx['title']}", "Groups (open one with reference(path='effects/<group>')):"]
            for k, g in groups.items():
                names = ", ".join(i["name"].split(" /")[0] for i in list(g["items"].values())[:3])
                lines.append(f"  effects/{k:<15} {g['title']} ({len(g['items'])}): {names}, ...")
            lines.append(f"Don't know the name? reference(query='...') or {fx['reverse_lookup']}")
            return "\n".join(lines)
        g = groups.get(parts[1])
        if not g:
            # allow effects/<slug> directly
            for gk, gv in groups.items():
                if parts[1] in gv["items"]:
                    return effect_detail(gk, parts[1])
            return _nope(path, [f"effects/{k}" for k in groups])
        if len(parts) == 2:
            lines = [f"{g['title']} effects (recipe: reference(path='effects/{parts[1]}/<slug>')):"]
            for slug, it in g["items"].items():
                lines.append(f"  {slug}: {it['name']}. {it['what']}")
            return "\n".join(lines)
        if parts[2] not in g["items"]:
            return _nope(path, [f"effects/{parts[1]}/{s}" for s in g["items"]])
        return effect_detail(parts[1], parts[2])
    return _nope(path, ["ui", "effects"])


def _nope(path, options):
    return f"No reference at '{path}'. Valid paths here: " + ", ".join(options[:20])


def search(query: str, n=6) -> str:
    terms = _terms(query)
    d = data()
    hits = []
    for k, e in d["ui"]["entries"].items():
        blob = " ".join(e.values()).lower()
        hits.append((sum(blob.count(t) for t in terms), f"ui/{k}", f"{e['site']}: {e['best_for']}"))
    for gk, g in d["effects"]["groups"].items():
        for slug, it in g["items"].items():
            blob = f"{slug} {it['name']} {it['what']} {g['title']}".lower()
            score = sum(3 + min(blob.count(t), 2) for t in terms if t in blob)
            hits.append((score, f"effects/{gk}/{slug}", f"{it['name']}. {it['what']}"))
    hits = [h for h in sorted(hits, key=lambda h: -h[0]) if h[0] > 0][:n]
    if not hits:
        return "No match. Browse with reference() instead."
    return "Best matches (open with reference(path=...)):\n" + "\n".join(f"  {p}: {s}" for _, p, s in hits)


_SYN = {"letter": "charact", "char": "charact", "glow": "light", "mouse": "cursor", "pointer": "cursor",
        "load": "loader", "wave": "ripple", "bg": "backgr", "shake": "shake", "type": "typ"}


def _terms(q: str) -> set:
    out = set()
    for w in re.findall(r"[a-z0-9]{3,}", q.lower()):
        if w in ("the", "and", "with", "that", "when", "for", "like", "effect", "appears", "thing"):
            continue
        out.add(_SYN.get(w, w[:6]))
    return out


def effect_detail(group: str, slug: str) -> str:
    item = data()["effects"]["groups"][group]["items"][slug]
    url = f"https://www.whatthefrontend.com/effects/{slug}/"
    cache = _CACHE / f"{slug}.txt"
    text = ""
    if cache.is_file() and time.time() - cache.stat().st_mtime < 30 * 86400:
        text = cache.read_text(encoding="utf-8")
    else:
        try:
            page = web.fetch_text(url)["text"]
            text = _trim_recipe(page, item["name"])
            cache.write_text(text, encoding="utf-8")
        except Exception as e:
            text = f"(could not fetch the full recipe: {e})"
    return f"{item['name']}  [{url}]\n{item['what']}\n\n{text}".strip()


def _trim_recipe(page: str, name: str, budget=3000) -> str:
    """Keep the parts that help build it; drop demo text, FAQ, related links, boilerplate."""
    i = page.find("\n# ")
    body = page[i + 1:] if i >= 0 else page
    sections = re.split(r"\n## ", body)
    keep = [sections[0].split("\n", 1)[-1].strip()]          # definition paragraph
    spec = ""
    for sec in sections[1:]:
        head, _, rest = sec.partition("\n")
        h = head.lower()
        if h.startswith(("what you", "when to use", "how it", "libraries")):
            rest = re.sub(r"\n\s*\n", "\n", rest.strip())
            keep.append(f"{head.strip()}: {rest}")
        elif h.startswith("ready to prompt"):
            spec = rest.replace("Copy", "").strip().strip("`")
    out = "\n\n".join(keep)
    blocks = list(re.finditer(r"```.*?```", out, re.S))
    for b in reversed(blocks[1:]):
        out = out[:b.start()] + "[another variant on the page]" + out[b.end():]
    out += "\nAccessibility: honour prefers-reduced-motion (turn the effect off) and keep real text in the DOM."
    if spec:
        out += f"\nOne-line spec: {spec}"
    if len(out) > budget:
        out = out[:budget] + "\n[recipe trimmed; full page: web_fetch the URL]"
    return out
