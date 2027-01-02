"""Mistakes that can be found without a model: files that don't parse, names that don't exist, links to files that aren't there.

Runs over the files a request changed, when the model says it is done. Only tools that are already on this PC are used, and nothing that
comes with the project is started: in Ask mode that would be a command the user never saw.
"""
import ast
import json
import re
import shutil
import subprocess
import tempfile
from html.parser import HTMLParser
from pathlib import Path

NO_WINDOW = 0x08000000
LIMIT = 12                     # problems reported at once
_NODE = (".js", ".mjs", ".cjs")


def _run(args, cwd, timeout=30):
    import os
    try:
        return subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                              creationflags=NO_WINDOW if os.name == "nt" else 0, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None


def _python(path: Path, text: str) -> list[str]:
    try:
        ast.parse(text, str(path))
    except (SyntaxError, ValueError) as e:
        return [f"line {getattr(e, 'lineno', 0) or 0}: {getattr(e, 'msg', None) or e}"]
    ruff = shutil.which("ruff")
    if not ruff:
        return []
    # undefined names, and names used before they have a value. Not style: that is the project's business
    r = _run([ruff, "check", "--isolated", "--no-cache", "--select", "F821,F823,F811", "--output-format", "json", str(path)], path.parent)
    try:
        return [f"line {x['location']['row']}: {x['message']}" for x in json.loads(r.stdout)] if r else []
    except (ValueError, KeyError, TypeError):
        return []


def _javascript(path: Path) -> list[str]:
    node = shutil.which("node")
    r = _run([node, "--check", str(path)], path.parent) if node else None
    if not r or r.returncode == 0 or re.search(r"import statement outside|Unexpected token 'export'|import\.meta", r.stderr):
        return []               # a module that only a bundler knows to be one
    why, line = re.search(r"^(\w*Error: .+)$", r.stderr, re.M), re.search(r":(\d+)\s*$", r.stderr.split("\n")[0])
    return [f"line {line.group(1) if line else '?'}: {why.group(1)}"] if why else []


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.scripts, self.ids, self.double, self._script = [], [], set(), [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        link = a.get("src") or (a.get("href") if tag == "link" else None)
        if link:
            self.links.append((self.getpos()[0], link))
        if a.get("id"):
            if a["id"] in self.ids:
                self.double.append((self.getpos()[0], a["id"]))
            self.ids.add(a["id"])
        if tag == "script" and not a.get("src") and (a.get("type") or "text/javascript") in ("text/javascript", "module"):
            self._script = (self.getpos()[0], a.get("type") == "module", [])

    def handle_data(self, data):
        if self._script:
            self._script[2].append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._script:
            self.scripts.append((self._script[0], self._script[1], "".join(self._script[2])))
            self._script = None


def _html(path: Path, text: str) -> list[str]:
    page, out = _Page(), []
    page.feed(text)
    for line, link in page.links:
        plain = re.split(r"[?#]", link)[0]
        # templates, other sites and paths from the server's root can't be judged from here
        if not plain or re.match(r"[a-z][\w+.-]*:|/|\{|<", plain, re.I) or "{{" in link or "{%" in link or "${" in link:
            continue
        if not (path.parent / plain).exists():
            out.append(f"line {line}: {link} doesn't exist")
    out += [f"line {line}: the id \"{i}\" is used twice" for line, i in page.double if "{" not in i]
    for line, module, code in page.scripts:
        if "{{" in code or "{%" in code:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / ("script.mjs" if module else "script.cjs")
            f.write_text("\n" * (line - 1) + code, encoding="utf-8")
            out += _javascript(f)
    return out


def look(path: Path) -> list[str]:
    """What is wrong with one file."""
    try:
        text = path.read_text(encoding="utf-8-sig")
        end = path.suffix.lower()
        if end in (".py", ".pyw"):
            return _python(path, text)
        if end in _NODE:
            return _javascript(path)
        if end in (".html", ".htm"):
            return _html(path, text)
        if end == ".json" and not re.search(r"^\s*(//|/\*)", text, re.M):
            json.loads(text)
    except json.JSONDecodeError as e:
        return [f"line {e.lineno}: {e.msg}"]
    except (OSError, UnicodeDecodeError, RecursionError, AssertionError):
        pass
    return []


def run(paths, before: dict, name) -> str:
    """What is wrong with these files that wasn't wrong before. `before` has the text of each file before the request, or None."""
    out = []
    for p in paths:
        p = Path(p)
        found = look(p) if p.is_file() else []
        old = before.get(str(p))
        if found and old:
            with tempfile.TemporaryDirectory() as tmp:         # the user's own old mistakes aren't this request's business
                f = Path(tmp) / p.name
                f.write_text(old, encoding="utf-8")
                known = {re.sub(r"^line \S+ ", "", x) for x in look(f)} if p.suffix.lower() not in (".html", ".htm") else set()
            found = [x for x in found if re.sub(r"^line \S+ ", "", x) not in known]
        out += [f"{name(p)}, {x}" for x in found]
    return "\n".join(f"- {x}" for x in out[:LIMIT]) + (f"\n- and {len(out) - LIMIT} more" if len(out) > LIMIT else "")
