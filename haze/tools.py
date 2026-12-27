"""The agent's tools. Every result is capped so one call can't flood the context."""
import base64
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from . import browser, config, mcp, references, skills, web

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
MAX_RESULT = 10_000          # chars handed back to the model per call (~2.8k tokens)
IGNORED_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".next", "target",
                ".gradle", ".idea", ".vs", ".cache", ".pytest_cache", ".mypy_cache", "obj"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


@dataclass
class Result:
    text: str                       # what the model sees
    summary: str = ""               # one line for the UI
    display: str = ""               # expanded view in the UI (defaults to text)
    ok: bool = True
    images: list = field(default_factory=list)   # data URLs to attach for vision models
    diff: str = ""
    undo: dict | None = None        # how to put the file back: {path, before, after}


class ToolError(Exception):
    pass


# ---------------------------------------------------------------------------
# helpers

def clip(text: str, limit: int = MAX_RESULT, what="output") -> str:
    if len(text) <= limit:
        return text
    head = int(limit * 0.4)
    tail = limit - head
    cut = len(text) - limit
    return (text[:head] + f"\n\n[... {cut:,} chars of {what} cut to protect context; "
            f"narrow the request to see them ...]\n\n" + text[-tail:])


def resolve(ctx, p: str) -> Path:
    if not p:
        raise ToolError("path is required")
    p = os.path.expandvars(os.path.expanduser(p.strip().strip('"')))
    path = Path(p)
    if not path.is_absolute():
        path = Path(ctx.cwd) / path
    return path.resolve()


def rel(ctx, path: Path) -> str:
    try:
        return str(path.relative_to(ctx.cwd))
    except ValueError:
        return str(path)


def _is_binary(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return b"\0" in f.read(8192)
    except OSError:
        return False


def read_text(path: Path) -> tuple[str, str]:
    """Text plus the encoding to write it back with (a BOM is kept: PowerShell 5.1 scripts need it)."""
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig", "replace"), "utf-8-sig"
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace"), "utf-8"


_SHRINK = """Add-Type -AssemblyName System.Drawing
$in = [Console]::OpenStandardInput(); $m = New-Object IO.MemoryStream; $in.CopyTo($m)
$im = [Drawing.Image]::FromStream($m); $k = [Math]::Min(1, %d / [Math]::Max($im.Width, $im.Height))
$b = New-Object Drawing.Bitmap ([int]($im.Width * $k)), ([int]($im.Height * $k))
$g = [Drawing.Graphics]::FromImage($b); $g.InterpolationMode = 'HighQualityBicubic'; $g.Clear('White')
$g.DrawImage($im, 0, 0, $b.Width, $b.Height); $o = New-Object IO.MemoryStream
$b.Save($o, [Drawing.Imaging.ImageFormat]::Jpeg); [Convert]::ToBase64String($o.ToArray())"""


def image_data_url(raw: bytes, ctype: str = "image/png", max_side=1280) -> str:
    """Big screenshots are shrunk first (with what Windows has built in), because every pixel costs context."""
    if len(raw) > 400_000:
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command", _SHRINK % max_side], input=raw,
                                 capture_output=True, timeout=30, creationflags=NO_WINDOW).stdout.strip()
            if len(out) > 1000:
                return "data:image/jpeg;base64," + out.decode("ascii")
        except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
            pass
    return f"data:{ctype};base64," + base64.b64encode(raw).decode()


def _walk(root: Path):
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in IGNORED_DIRS and not d.startswith(".")]
        for fn in fns:
            yield Path(dp) / fn


# ---------------------------------------------------------------------------
# file tools

def read_file(ctx, path, offset=1, limit=250):
    p = resolve(ctx, path)
    if not p.exists():
        near = difflib.get_close_matches(p.name, [x.name for x in p.parent.glob("*")] if p.parent.is_dir() else [], 3)
        raise ToolError(f"{rel(ctx, p)} does not exist." + (f" Similar: {', '.join(near)}" if near else ""))
    if p.is_dir():
        return list_dir(ctx, str(p), 1)
    if p.suffix.lower() in IMAGE_EXT:
        return view_image(ctx, str(p))
    if _is_binary(p):
        raise ToolError(f"{rel(ctx, p)} is a binary file ({p.stat().st_size:,} bytes).")
    text, _ = read_text(p)
    lines = text.splitlines()
    offset = max(1, int(offset or 1))
    limit = max(1, min(int(limit or 250), 600))
    chunk = lines[offset - 1: offset - 1 + limit]
    width = len(str(offset + len(chunk)))
    shown, used = [], 0
    for i, l in enumerate(chunk, offset):
        row = f"{i:>{width}}| {l[:400]}{' [line cut]' if len(l) > 400 else ''}"
        used += len(row) + 1
        if used > MAX_RESULT - 300:      # stop on a whole line, so the header below stays true
            break
        shown.append(row)
    body = "\n".join(shown)
    ctx.files_read[str(p).lower()] = p.stat().st_mtime
    end = offset + len(shown) - 1
    head = f"{rel(ctx, p)}: lines {offset}-{end} of {len(lines)}"
    if end < len(lines):
        head += f" (more below; read_file offset={end + 1})"
    return Result(head + "\n" + body, f"{rel(ctx, p)} · {offset}-{end}")


def _entries(folder: Path):
    try:
        return sorted(folder.iterdir(), key=lambda c: (not c.is_dir(), c.name.lower()))
    except OSError:
        return []


def overview(root: str, limit=40) -> str:
    """The project's top level in one line, so the model starts out knowing what is there (and when nothing is)."""
    folder = Path(root)
    names = [c.name + ("/" if c.is_dir() else "") for c in _entries(folder) if not c.name.startswith(".")]
    if names:
        return "Contains: " + ", ".join(names[:limit]) + (f", and {len(names) - limit} more" if len(names) > limit else "")
    near = [c.name for c in _entries(folder.parent) if c.is_dir() and c != folder and not c.name.startswith(".")][:20]
    return "This folder is EMPTY. If the user talks about files that exist, they opened the wrong folder or mean another one: say so." + (
        f" Folders next to it, in {folder.parent}: {', '.join(near)}" if near else "")


def list_dir(ctx, path="", depth=2):
    p = resolve(ctx, path) if path else Path(ctx.cwd)
    if not p.is_dir():
        raise ToolError(f"{rel(ctx, p)} is not a folder.")
    rows, left = [], 0

    def show(folder, level):
        nonlocal left
        for c in _entries(folder):
            if len(rows) >= 250:
                left += 1
                continue
            pad = "  " * level
            if not c.is_dir():
                try:
                    rows.append(f"{pad}{c.name}  ({c.stat().st_size:,} B)")
                except OSError:
                    rows.append(pad + c.name)
                continue
            closed = c.name in IGNORED_DIRS or c.name.startswith(".") or level + 1 >= depth
            rows.append(f"{pad}{c.name}/" + (f"  ({len(_entries(c))} inside)" if closed else ""))
            if not closed:
                show(c, level + 1)
    depth = max(1, min(int(depth or 2), 5))
    show(p, 0)
    name = rel(ctx, p) if p != Path(ctx.cwd) else "."
    if not rows:
        return Result(f"{p} is empty. {overview(str(p)).partition('say so.')[2].strip()}", f"{name} · empty")
    return Result(f"{p}\n" + "\n".join(rows) + (f"\n[{left} more; list a subfolder]" if left else ""), f"{name} · {len(rows)} entries")


def _check_fresh(ctx, p: Path):
    key = str(p).lower()
    if key not in ctx.files_read:
        raise ToolError(f"Read {rel(ctx, p)} with read_file before editing it, so the edit is based on its real contents.")
    if abs(p.stat().st_mtime - ctx.files_read[key]) > 0.01:
        raise ToolError(f"{rel(ctx, p)} changed since you read it. Read it again first.")


def _undo(path: Path, before: bytes | None) -> dict:
    return {"path": str(path), "before": None if before is None else base64.b64encode(before).decode(),
            "after": hashlib.sha256(path.read_bytes()).hexdigest()}


def undo_edit(undo: dict) -> str:
    """Put a file back to how it was before one edit. Refuses if anything changed it since."""
    p = Path(undo["path"])
    if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != undo["after"]:
        raise ToolError(f"{p.name} has changed since this edit. Undo the newer edits to it first.")
    if undo["before"] is None:
        p.unlink()
        return f"Removed {p.name}"
    p.write_bytes(base64.b64decode(undo["before"]))
    return f"Put {p.name} back"


def write_file(ctx, path, content):
    p = resolve(ctx, path)
    existed = p.exists()
    if existed:
        _check_fresh(ctx, p)
        old, enc = read_text(p)
    else:
        old, enc = "", "utf-8"
    enc = enc if enc.startswith("utf-8") else "utf-8"
    before = p.read_bytes() if existed else None
    p.parent.mkdir(parents=True, exist_ok=True)
    nl = "\r\n" if "\r\n" in old else "\n"
    data = content.replace("\r\n", "\n")
    if nl == "\r\n":
        data = data.replace("\n", "\r\n")
    with open(p, "w", encoding=enc, newline="") as f:
        f.write(data)
    ctx.files_read[str(p).lower()] = p.stat().st_mtime
    diff = make_diff(old, content, rel(ctx, p))
    n = len(content.splitlines())
    size = f"{n} line" + "s" * (n != 1)
    return Result(f"{'Overwrote' if existed else 'Created'} {rel(ctx, p)} ({size}).", f"{rel(ctx, p)} · {size}", diff=diff, undo=_undo(p, before))


def _find_loosely(src: str, old: str):
    """The one block whose lines equal `old` apart from trailing spaces, or apart from being indented by a
    different amount. Returns (start, end, how to re-indent the replacement), else None."""
    want = [l.rstrip() for l in old.strip("\n").split("\n")]
    if not any(want):
        return None
    lines = src.split("\n")
    have = [l.rstrip() for l in lines]
    first = next(n for n, l in enumerate(want) if l)
    lead = want[first][:len(want[first]) - len(want[first].lstrip())]
    hits = [(i, lead) for i in range(len(have) - len(want) + 1) if have[i:i + len(want)] == want]
    if not hits:
        for i in range(len(have) - len(want) + 1):
            line = have[i + first]
            if line.lstrip() != want[first].lstrip():
                continue
            real = line[:len(line) - len(line.lstrip())]
            if all(h == (real + w[len(lead):] if w.startswith(lead) else w) for h, w in zip(have[i:i + len(want)], want)):
                hits.append((i, real))
    if len(hits) != 1:
        return None
    i, real = hits[0]
    start = sum(len(l) + 1 for l in lines[:i])
    end = start + len("\n".join(lines[i:i + len(want)]))
    end += 1 if old.endswith("\n") and end < len(src) else 0
    return start, end, lambda text: "\n".join(real + l[len(lead):] if l.strip() and l.startswith(lead) else l for l in text.split("\n"))


def _unnumbered(text: str) -> str:
    """Without the "12| " prefixes, in case the model copied them along from read_file."""
    lines = text.split("\n")
    return "\n".join(re.sub(r"^ *\d+\| ?", "", l) for l in lines) if all(re.match(r" *\d+\|", l) for l in lines if l.strip()) else text


def edit_list(args: dict) -> list[dict]:
    """The changes in one edit_file call, whether it has one or several."""
    edits = list(args.get("edits") or [])
    if args.get("old_string") is not None or not edits:
        edits.insert(0, {k: args.get(k) for k in ("old_string", "new_string", "replace_all")})
    return edits


def apply_edits(src: str, edits: list[dict]) -> tuple[str, int, list[str]]:
    """(new text, replacements made, the new pieces as they ended up in the file). All of them work or none is made."""
    made, pieces = 0, []
    for n, e in enumerate(edits, 1):
        which = f"Edit {n} of {len(edits)}: " if len(edits) > 1 else ""
        nothing = " Nothing was changed." if len(edits) > 1 else ""
        if not isinstance(e, dict) or not isinstance(e.get("old_string"), str) or not isinstance(e.get("new_string"), str):
            raise ToolError(f"{which}old_string and new_string are both needed.{nothing}")
        old, new = e["old_string"].replace("\r\n", "\n"), e["new_string"].replace("\r\n", "\n")
        if old.strip() and old not in src and _unnumbered(old) != old:
            old, new = _unnumbered(old), _unnumbered(new)
        if old == new:
            raise ToolError(f"{which}old_string and new_string are identical.{nothing}")
        count = src.count(old) if old else 0
        if count > 1 and not e.get("replace_all"):
            at = [src[:m.start()].count("\n") + 1 for m in re.finditer(re.escape(old), src)][:8]
            raise ToolError(f"{which}old_string appears {count} times (lines {', '.join(map(str, at))}). Add surrounding lines to make it "
                            f"unique, or set replace_all.{nothing}")
        if count:
            src, made = src.replace(old, new), made + count
        else:
            spot = _find_loosely(src, old)
            if not spot:
                lines, first = src.splitlines(), old.strip().splitlines()[0] if old.strip() else ""
                near = difflib.get_close_matches(first, lines, 1, 0.6)
                hint = ""
                if near:
                    ln = lines.index(near[0]) + 1
                    hint = " The closest place reads:\n" + "\n".join(
                        f"{i}| {lines[i - 1][:200]}" for i in range(max(1, ln - 1), min(len(lines), ln + 5) + 1)) + "\nCopy the text exactly."
                raise ToolError(f"{which}old_string was not found.{nothing}{hint}")
            new = spot[2](new)
            src, made = src[:spot[0]] + new + src[spot[1]:], made + 1
        pieces.append(new)
    return src, made, pieces


def edit_file(ctx, path, old_string=None, new_string=None, replace_all=False, edits=None):
    p = resolve(ctx, path)
    if not p.exists():
        raise ToolError(f"{rel(ctx, p)} does not exist. Use write_file to create it.")
    _check_fresh(ctx, p)
    text, enc = read_text(p)
    src = text.replace("\r\n", "\n")
    src_new, count, pieces = apply_edits(src, edit_list({"old_string": old_string, "new_string": new_string,
                                                         "replace_all": replace_all, "edits": edits}))
    out = src_new.replace("\n", "\r\n") if "\r\n" in text else src_new
    try:
        data = out.encode(enc)
    except UnicodeEncodeError:       # the edit added characters the old encoding can't hold
        data = out.encode("utf-8")
    before = p.read_bytes()
    p.write_bytes(data)
    ctx.files_read[str(p).lower()] = p.stat().st_mtime
    diff = make_diff(src, src_new, rel(ctx, p))
    added = sum(1 for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++"))
    removed = sum(1 for l in diff.splitlines() if l.startswith("-") and not l.startswith("---"))
    # show the model the edited regions so it stays grounded in the real file
    lines, shown = src_new.splitlines(), []
    for new in pieces[:8]:
        pos = src_new.find(new) if new.strip() else -1
        if pos >= 0:
            start = src_new[:pos].count("\n") + 1
            shown.append("\n".join(f"{i}| {lines[i - 1][:300]}" for i in range(
                max(1, start - 2), min(len(lines), start + new.count("\n") + 2) + 1)))
    msg = f"Edited {rel(ctx, p)} ({count} replacement{'s' if count > 1 else ''}, +{added} -{removed})."
    if shown:
        msg += "\nNow reads:\n" + clip("\n...\n".join(shown), 3000)
    return Result(msg, f"{rel(ctx, p)} · +{added} -{removed}", diff=diff, undo=_undo(p, before))


def make_diff(a: str, b: str, name: str) -> str:
    d = difflib.unified_diff(a.replace("\r\n", "\n").splitlines(), b.replace("\r\n", "\n").splitlines(),
                             f"a/{name}", f"b/{name}", n=2, lineterm="")
    lines = list(d)
    if len(lines) > 400:
        lines = lines[:400] + [f"... {len(lines) - 400} more diff lines"]
    return "\n".join(lines)


def _glob_regex(pattern: str):
    """Compile a glob: * and ? stay inside one folder, ** crosses folders, {a,b} is a choice."""
    pat = pattern.replace("\\", "/").removeprefix("./")
    if "/" not in pat:
        pat = "**/" + pat
    out, depth, i = "", 0, 0
    while i < len(pat):
        c = pat[i]
        if pat.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
            continue
        if pat.startswith("**", i):
            out, i = out + ".*", i + 2
            continue
        if c == "*":
            out += "[^/]*"
        elif c == "?":
            out += "[^/]"
        elif c == "{" and "}" in pat[i:]:
            out, depth = out + "(?:", depth + 1
        elif c == "}" and depth:
            out, depth = out + ")", depth - 1
        elif c == "," and depth:
            out += "|"
        else:
            out += re.escape(c)
        i += 1
    return re.compile(out, re.I)


def find_files(root: str, query: str, n=8) -> list[str]:
    """Files for the @ menu: best matches on the name first, then anywhere in the path."""
    q, hits = query.lower().replace("\\", "/"), []
    for i, f in enumerate(_walk(Path(root))):
        if i > 20_000:
            break
        r = f.relative_to(root).as_posix()
        name, low = f.name.lower(), r.lower()
        if q in low:
            hits.append((0 if name.startswith(q) else 1 if q in name else 2, len(r), r))
    return [h[2] for h in sorted(hits)[:n]]


SKIP_NOTE = "Skipped: hidden, dependency and build folders (node_modules, dist, build...). Pass path= to look inside one."


def glob_files(ctx, pattern, path=""):
    root = resolve(ctx, path) if path else Path(ctx.cwd)
    if not root.is_dir():
        raise ToolError(f"{rel(ctx, root)} is not a folder.")
    rx = _glob_regex(pattern)
    hits = []
    for f in _walk(root):
        r = f.relative_to(root).as_posix()
        if rx.fullmatch(r):
            try:
                hits.append((f.stat().st_mtime, r))
            except OSError:
                pass
        if len(hits) > 5000:
            break
    hits.sort(reverse=True)
    shown = [h[1] for h in hits[:150]]
    more = f"\n[{len(hits) - 150} more; narrow the pattern]" if len(hits) > 150 else ""
    if not hits:
        return Result(f"No files match {pattern} under {rel(ctx, root) or '.'}. {SKIP_NOTE}", f"{pattern} · 0 files")
    return Result("\n".join(shown) + more, f"{pattern} · {len(hits)} files")


def grep(ctx, pattern, path="", glob="", ignore_case=False, files_only=False):
    root = resolve(ctx, path) if path else Path(ctx.cwd)
    if not root.exists():
        raise ToolError(f"{rel(ctx, root)} does not exist.")
    out = []
    if shutil.which("rg"):
        cmd = ["rg", "--line-number", "--no-heading", "--color=never", "--max-columns=300", "-m", "30"]
        if ignore_case:
            cmd.append("-i")
        if files_only:
            cmd.append("-l")
        if glob:
            cmd += ["-g", glob]
        cmd += ["-e", pattern, str(root)]
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=NO_WINDOW, timeout=60)
        if r.returncode > 1:
            raise ToolError(f"search failed: {r.stderr.strip()[:300]}")
        out = [l.replace(str(root) + os.sep, "") for l in r.stdout.splitlines()]
    else:
        try:
            rx = re.compile(pattern, re.I if ignore_case else 0)
        except re.error as e:
            raise ToolError(f"bad regex: {e}")
        glob_rx = _glob_regex(glob) if glob else None
        files = [root] if root.is_file() else _walk(root)
        for f in files:
            if glob_rx and root.is_dir() and not glob_rx.fullmatch(f.relative_to(root).as_posix()):
                continue
            if f.suffix.lower() in IMAGE_EXT or _is_binary(f):
                continue
            try:
                with open(f, encoding="utf-8", errors="replace") as fh:
                    for n, line in enumerate(fh, 1):
                        if rx.search(line):
                            r_ = rel(ctx, f) if root.is_file() else f.relative_to(root).as_posix()
                            if files_only:
                                out.append(r_)
                                break
                            out.append(f"{r_}:{n}:{line.rstrip()[:300]}")
            except OSError:
                continue
            if len(out) > 2000:
                break
    total = len(out)
    shown = out[:80]
    if not out:
        return Result(f"No matches for /{pattern}/ in {rel(ctx, root) or '.'}. {SKIP_NOTE}", f"/{pattern}/ · 0 matches")
    more = f"\n[{total - 80} more matches; narrow with path= or glob=]" if total > 80 else ""
    return Result(clip("\n".join(shown) + more), f"/{pattern}/ · {total} {'files' if files_only else 'matches'}")


# ---------------------------------------------------------------------------
# shell

_jobs: dict[str, dict] = {}         # id -> {proc, log, command, read: how much of the log the model has seen}
END = "__HAZE_END__"                # the last line of every command: its exit code and folder


def stop_background():
    """Called when Haze Code quits, so dev servers it started don't linger."""
    for j in _jobs.values():
        if j["proc"].poll() is None:
            kill_tree(j["proc"].pid)


def _shell_exe():
    return "pwsh" if shutil.which("pwsh") else "powershell"


def shell(ctx, command, timeout=120, background=False):
    timeout = max(5, min(int(timeout or 120), 600))
    cwd = ctx.cwd.replace("'", "''")
    script = ("$ProgressPreference='SilentlyContinue';"
              "[Console]::OutputEncoding=[Text.Encoding]::UTF8;$OutputEncoding=[Text.Encoding]::UTF8;"
              f"Set-Location -LiteralPath '{cwd}';\n{command}\n"
              # exit code of the last statement; 5.1 flags any native stderr as failure, so check for that
              f";$__ok=$?;$__c=if($__ok){{0}}elseif($LASTEXITCODE){{$LASTEXITCODE}}"
              f"elseif($Error.Count -and $Error[0].FullyQualifiedErrorId -like 'NativeCommandError*'){{0}}else{{1}};"
              f"Write-Output \"`n{END}$__c|$((Get-Location).Path)\"")
    args = [_shell_exe(), "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned"]
    if len(script) < 24_000:
        args += ["-Command", script]
    else:                                   # longer than Windows lets a command line be
        f = config.CACHE / f"cmd-{hashlib.sha256(script.encode()).hexdigest()[:12]}.ps1"
        f.write_text(script, encoding="utf-8-sig")
        args += ["-File", str(f)]
    if background:
        jid = uuid.uuid4().hex[:4]
        log = config.LOGS / f"bg-{jid}.log"
        with open(log, "w", encoding="utf-8") as fh:
            p = subprocess.Popen(args, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 creationflags=NO_WINDOW, cwd=ctx.cwd)
        _jobs[jid] = {"proc": p, "log": log, "command": command, "read": 0}
        ctx.emit("console", {"text": f"[background job {jid}] {command}\n"})
        out, state = _job_news(jid, 2.5)
        return Result(f"Started background job {jid} ({state}). First output:\n{clip(out, 3000) or '(none yet)'}\n"
                      f"Read more later with job(id=\"{jid}\"), stop it with job(id=\"{jid}\", action=\"stop\").",
                      f"job {jid} · {command.strip().splitlines()[0][:60]}")
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         creationflags=NO_WINDOW, cwd=ctx.cwd)
    ctx.running.append(p)
    ctx.emit("console", {"text": f"\n{_prompt_label(ctx)} {command}\n", "cmd": True})
    lines, code, newcwd, timed_out = [], None, None, False

    def reader():
        nonlocal code, newcwd
        for raw in iter(p.stdout.readline, b""):
            line = raw.decode("utf-8", "replace")
            if line.startswith(END):
                c, _, d = line[len(END):].strip().partition("|")
                code = int(c) if c.lstrip("-").isdigit() else None
                newcwd = d
                continue
            lines.append(line)
            ctx.emit("console", {"text": line})

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    t0 = time.time()
    while t.is_alive():
        t.join(0.2)
        if ctx.cancel.is_set() or time.time() - t0 > timeout:
            timed_out = not ctx.cancel.is_set()
            kill_tree(p.pid)
            t.join(2)
            break
    try:
        p.wait(5)
    except subprocess.TimeoutExpired:
        pass
    if not t.is_alive():
        p.stdout.close()
    if p in ctx.running:
        ctx.running.remove(p)
    if newcwd and os.path.isdir(newcwd) and newcwd != ctx.cwd:
        ctx.cwd = newcwd
    out = "".join(lines).strip("\n")
    if code is None:
        code = p.returncode if p.returncode is not None else -1
    status = f"exit {code}" + (f", timed out after {timeout}s (use background=true for servers/watchers)" if timed_out else "")
    ctx.emit("console", {"text": f"[{status}]\n", "status": True})
    body = clip(out, what="command output") if out else "(no output)"
    return Result(f"{body}\n[{status}]", f"{command.strip().splitlines()[0][:80]} · {status}", display=out or "(no output)",
                  ok=(code == 0 and not timed_out))


def _job_news(jid, wait=0.0) -> tuple[str, str]:
    """(output the model hasn't seen yet, "running" or "exit N"). Waits up to `wait` seconds for some to arrive."""
    j, end = _jobs[jid], time.time() + wait
    while True:
        done = j["proc"].poll()
        with open(j["log"], "rb") as f:
            f.seek(j["read"])
            raw = f.read()
        if raw.strip() or done is not None or time.time() > end:
            break
        time.sleep(0.2)
    if done is None:
        raw = raw[:raw.rfind(b"\n") + 1]                 # only whole lines: the rest comes next time
    j["read"] += len(raw)
    text = raw.decode("utf-8", "replace")
    m = re.search(rf"\n?{END}(-?\d+)\|.*", text)
    if m:
        j["code"], text = m.group(1), text[:m.start()] + text[m.end():]
    return text.strip("\r\n"), "running" if done is None else f"exit {j.get('code', done)}"


def job(ctx, id="", action="read", wait=0):
    if not id:
        rows = [f"{k}  {'running' if j['proc'].poll() is None else 'finished'}  {j['command'].strip().splitlines()[0][:100]}"
                for k, j in _jobs.items()]
        return Result("\n".join(rows) or "No background jobs.", f"{len(rows)} jobs")
    if id not in _jobs:
        raise ToolError(f"No job {id!r}. Jobs: {', '.join(_jobs) or 'none'}.")
    if action == "stop":
        kill_tree(_jobs[id]["proc"].pid)
        out, _ = _job_news(id, 1)
        return Result(f"Stopped job {id}." + (f" Last output:\n{clip(out, 3000)}" if out else ""), f"{id} · stopped")
    out, state = _job_news(id, max(0, min(float(wait or 0), 60)))
    return Result(f"[job {id}: {state}]\n{clip(out, what='output') or '(no new output)'}", f"{id} · {state}", ok=state in ("running", "exit 0"))


def _prompt_label(ctx):
    return f"PS {ctx.cwd}>"


def kill_tree(pid):
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, creationflags=NO_WINDOW)


def run_user_command(ctx, command):
    """`!cmd` from the user: same shell, output streamed to the console."""
    return shell(ctx, command, timeout=600)


# ---------------------------------------------------------------------------
# web

def web_search(ctx, query, also=None, recent="", site=""):
    also = [also] if isinstance(also, str) else [str(x) for x in also or []]
    try:
        res, limited = web.search(query, also=also[:3], recent=recent if recent in web.RECENT else "", site=site)
    except Exception as e:
        raise ToolError(f"search failed: {e}")
    note = ("Whole-web search is unavailable right now, so these come only from Stack Overflow, "
            "MDN, GitHub and Wikipedia.\n") if limited else ""
    if not res:
        return Result(f"{note}No results for {query!r}. That doesn't mean nothing exists: use fewer or other words, drop "
                      "recent/site, or web_fetch a likely official URL.", f"{query} · 0 results")
    lines = [f"{i}. {r['title']}{'  (' + r['date'] + ')' if r.get('date') else ''}\n   {r['url']}\n   {r['snippet']}"
             for i, r in enumerate(res, 1)]
    return Result(note + "\n".join(lines) + "\nThese are excerpts. Open the best one with web_fetch(url, focus=...) before relying on details.",
                  f"{query} · {len(res)} results")


def web_fetch(ctx, url, focus="", page=1):
    if not re.match(r"https?://", url or ""):
        raise ToolError("url must start with http:// or https://")
    doc = ctx.page_cache.get(url)
    if not doc:
        try:
            doc = web.fetch_text(url)
        except Exception as e:
            raise ToolError(f"fetch failed: {e}")
        if doc["kind"] == "image":
            return _image_result(ctx, doc["bytes"], doc["ctype"], url, "")
        ctx.page_cache[url] = doc
    text = doc["text"]
    title = doc.get("title") or url
    budget = 7000
    if len(text) < 200:
        why = "(almost no text: the page is probably built by JavaScript" + (
            ". Open it with the browser tool instead)" if browser.available() else ")")
        return Result(f"{title}\n{url}\n\n{text}\n{why}", f"{url} · empty")
    links = web.pick_links(doc.get("links") or [], focus)
    body = web.focus_chunks(text, focus, budget) if focus and len(text) > budget else ""
    if body:
        note = f"[passages about {focus!r}, from {len(text):,} characters; page=1 reads it from the top]"
    else:
        page = max(1, int(page or 1))
        pages = (len(text) + budget - 1) // budget
        body = text[(page - 1) * budget: page * budget]
        note = ("" if not focus or len(text) <= budget else f"[nothing on the page matched {focus!r}] ") + f"[page {page}/{pages}" + (
            f"; page={page + 1} for more, or focus='...' for just the relevant parts]" if page < pages else "]")
    more = "\n\nLinks on the page:\n" + "\n".join(f"- {t}: {u}" for t, u in links) if links else ""
    return Result(f"{title}\n{doc['url']}\n{note}\n\n{body}{more}", f"{url} · {len(body):,} chars")


def browse(ctx, action, url="", ref=None, text="", key="", code=""):
    if not browser.available():
        raise ToolError("The browser pane only exists in Haze Code's own window.")
    try:
        if action == "open":
            return Result(browser.open_page(url, ctx.cwd), url)
        if action == "read":
            return Result(browser.read(8000), "read the page")
        if action == "click":
            return Result(browser.click(ref), f"clicked [{ref}]")
        if action == "type":
            return Result(browser.type_text(ref, text, enter=key == "Enter"), f"typed in [{ref}]")
        if action == "key":
            browser.key(key)
            time.sleep(0.2)
            return Result(browser.read(2500), f"pressed {key}")
        if action == "js":
            return Result(clip(browser.run_js(code)), "ran JavaScript")
        if action == "console":
            rows = [f"{x['level']}: {x['text']}" for x in browser.console()]
            return Result(clip("\n".join(rows[-60:])) or "(the console is empty)", f"{len(rows)} console lines")
        if action == "screenshot":
            head, _, data = browser.screenshot().partition(",")
            return _image_result(ctx, base64.b64decode(data), "image/jpeg", "of the browser pane", text)
    except browser.BrowserError as e:
        raise ToolError(str(e))
    raise ToolError("action must be open, read, click, type, key, screenshot, console or js")


# ---------------------------------------------------------------------------
# images

def view_image(ctx, path, question=""):
    if re.match(r"https?://", path or ""):
        try:
            raw, ctype, _ = web.http_get(path, accept="image/*")
        except Exception as e:
            raise ToolError(f"could not download image: {e}")
    else:
        p = resolve(ctx, path)
        if not p.is_file():
            raise ToolError(f"{rel(ctx, p)} does not exist.")
        raw = p.read_bytes()
        ext = p.suffix.lower().lstrip(".")
        ctype = "image/" + ("jpeg" if ext in ("jpg", "jpeg") else ext)
    return _image_result(ctx, raw, ctype, path, question)


def _image_result(ctx, raw, ctype, label, question):
    url = image_data_url(raw, ctype or "image/png")
    if ctx.vision:
        return Result(f"Image {label} is attached in the next message. Look at it before answering.",
                      f"{label} · attached", images=[url])
    # the main model can't see: ask the vision helper model to describe it
    desc = ctx.describe_image(url, question)
    return Result(f"The image was read successfully. A vision model looked at {label} for you. Everything between the "
                  f"lines is what the picture shows, including any error messages in it.\n-----\n{desc}\n-----",
                  f"{label} · described by helper", display=desc, images=[])


# ---------------------------------------------------------------------------
# reference, todo, task

def reference(ctx, path="", query=""):
    text = references.lookup(path, query)
    return Result(text, f"{path or query or 'index'}")


def todo(ctx, items=None, updates=None):
    state = lambda x: (lambda v: v if v in ("pending", "in_progress", "done") else "pending")(          # noqa: E731
        str(x or "pending").replace(" ", "_").replace("completed", "done").lower())
    plan = [dict(i) for i in ctx.session.todo]
    if items:
        plan = [{"text": i[:200], "status": "pending"} if isinstance(i, str) else
                {"text": str(i.get("text") or i.get("content") or "")[:200], "status": state(i.get("status"))} for i in items]
    for u in updates or []:
        n = int(u.get("step", 0))
        if not 1 <= n <= len(plan) + 1 or (n == len(plan) + 1 and not u.get("text")):
            raise ToolError(f"There is no step {n}. The plan has {len(plan)} steps; to add one, give step={len(plan) + 1} and its text.")
        if n > len(plan):
            plan.append({"text": "", "status": "pending"})
        if u.get("text"):
            plan[n - 1]["text"] = str(u["text"])[:200]
        if u.get("status"):
            plan[n - 1]["status"] = state(u["status"])
    if not plan:
        raise ToolError("Give items (the steps) to start a plan.")
    ctx.set_todo(plan)
    done = sum(i["status"] == "done" for i in plan)
    mark = {"done": "x", "in_progress": ">", "pending": " "}
    return Result("\n".join(f"{n}. [{mark[i['status']]}] {i['text']}" for n, i in enumerate(plan, 1)), f"{done}/{len(plan)} done")


def skill(ctx, name):
    try:
        return Result(skills.load(ctx.session.root, name), name)
    except KeyError as e:
        raise ToolError(f"No skill {name!r}. Skills: {e.args[0]}.")


def _mcp(ctx, name, args) -> Result:
    try:
        text, images, ok = mcp.call(name, args, ctx.cancel)
    except mcp.McpError as e:
        raise ToolError(str(e))
    label = describe_call(name, args)
    if images and not ctx.vision:
        text += "".join(f"\n\n[Image {n}, described by the vision helper]\n{ctx.describe_image(u, '')}" for n, u in enumerate(images, 1))
        images = []
    return Result(clip(text), label[:100], display=text, ok=ok, images=images)


def task(ctx, prompt):
    answer = ctx.run_subagent(prompt)
    return Result(clip(answer, 3000, "sub-agent report"), prompt[:80], display=answer)


# ---------------------------------------------------------------------------
# registry

def _fn(name, desc, props, required):
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props, "required": required}}}


S = lambda d: {"type": "string", "description": d}          # noqa: E731
I = lambda d: {"type": "integer", "description": d}         # noqa: E731
B = lambda d: {"type": "boolean", "description": d}         # noqa: E731

_STATUS = {"type": "string", "enum": ["pending", "in_progress", "done"]}

TOOLS = {
    "read_file": (read_file, "read", _fn("read_file",
        "Read a text file with line numbers (250 lines per call). Also shows an image file.",
        {"path": S("File path, relative to the project or absolute"), "offset": I("First line, default 1"),
         "limit": I("Lines to read, default 250, max 600")}, ["path"])),
    "write_file": (write_file, "edit", _fn("write_file",
        "Create a new file or replace a whole file. For changes to an existing file prefer edit_file.",
        {"path": S("File path"), "content": S("Full file content")}, ["path", "content"])),
    "edit_file": (edit_file, "edit", _fn("edit_file",
        "Replace exact, unique text in a file you have read. Copy old_string from read_file output, without the line-number prefix. "
        "For several changes to one file, send them all at once in edits; either all are made or none.",
        {"path": S("File path"), "old_string": S("Exact existing text"), "new_string": S("Replacement text"),
         "replace_all": B("Replace every occurrence"),
         "edits": {"type": "array", "description": "Several changes, made in order, instead of old_string/new_string", "items": {
             "type": "object", "properties": {"old_string": {"type": "string"}, "new_string": {"type": "string"},
                                              "replace_all": {"type": "boolean"}}, "required": ["old_string", "new_string"]}}}, ["path"])),
    "list_dir": (list_dir, "read", _fn("list_dir",
        "Show a folder as a tree with file sizes. The quickest way to see what is in a project.",
        {"path": S("Folder, default the project root"), "depth": I("Levels to open, default 2, max 5")}, [])),
    "glob": (glob_files, "read", _fn("glob",
        "Find files by name pattern, newest first. Example: **/*.tsx",
        {"pattern": S("Glob pattern"), "path": S("Folder to search, default project root")}, ["pattern"])),
    "grep": (grep, "read", _fn("grep",
        "Search file contents with a regex. Returns path:line:text.",
        {"pattern": S("Regular expression"), "path": S("File or folder, default project root"),
         "glob": S("Only files matching this, e.g. *.py"), "ignore_case": B("Case-insensitive"),
         "files_only": B("List matching files only")}, ["pattern"])),
    "shell": (shell, "exec", _fn("shell",
        "Run a PowerShell command in the project folder and return its output. Not interactive. Use background=true for servers and watchers.",
        {"command": S("PowerShell command"), "timeout": I("Seconds, default 120, max 600"),
         "background": B("Keep it running and return right away with a job id")}, ["command"])),
    "job": (job, "read", _fn("job",
        "Background jobs started with shell(background=true): read the output that is new since last time, or stop one. No id lists them.",
        {"id": S("Job id"), "action": {"type": "string", "enum": ["read", "stop"]},
         "wait": I("Seconds to wait for new output, default 0, max 60")}, [])),
    "web_search": (web_search, "net", _fn("web_search",
        "Search the whole web. Returns titles, URLs, dates and excerpts.",
        {"query": S("What you want to know, in plain words"),
         "also": {"type": "array", "items": {"type": "string"}, "description": "1-3 other keyword searches for the same thing, 3-6 words each"},
         "recent": {"type": "string", "enum": ["day", "week", "month", "year"], "description": "Only pages this new"},
         "site": S("Only this website, e.g. docs.python.org")}, ["query"])),
    "web_fetch": (web_fetch, "net", _fn("web_fetch",
        "Read a web page as text. Pass focus to get only the passages about that topic.",
        {"url": S("http(s) URL"), "focus": S("What you need from the page"), "page": I("Page number for long documents")},
        ["url"])),
    "view_image": (view_image, "read", _fn("view_image",
        "Look at an image file or image URL (screenshots, mockups, diagrams).",
        {"path": S("Image path or URL"), "question": S("What to look for")}, ["path"])),
    "reference": (reference, "read", _fn("reference",
        "Design reference library: UI screen/flow sources and 92 named frontend effects with build recipes. "
        "Call with no arguments for the index, then drill down one path level at a time.",
        {"path": S("e.g. 'ui', 'effects/scroll', 'effects/scroll/parallax-hero'"),
         "query": S("Describe what you want to find a path")}, [])),
    "todo": (todo, "read", _fn("todo",
        "Your step-by-step plan for multi-step work. Send items once to start it, then only the steps that change in updates.",
        {"items": {"type": "array", "description": "The whole plan, to start or replace it", "items": {"type": "object", "properties": {
            "text": {"type": "string"}, "status": _STATUS}, "required": ["text"]}},
         "updates": {"type": "array", "description": "Changed steps only", "items": {"type": "object", "properties": {
             "step": I("Step number, from 1"), "status": _STATUS, "text": {"type": "string"}}, "required": ["step"]}}}, [])),
    "task": (task, "read", _fn("task",
        "Hand a self-contained research question to a sub-agent with a fresh context (read-only tools). "
        "Use it for broad searches so their noise stays out of your context. Returns its short report.",
        {"prompt": S("Full instructions; the sub-agent sees nothing else")}, ["prompt"])),
    "skill": (skill, "read", _fn("skill",
        "Load one of the skills listed in your instructions, before starting work it covers.", {"name": S("Skill name")}, ["name"])),
    "browser": (browse, "net", _fn("browser",
        "A real browser next to the chat, which the user sees too. Use it to test web pages you build and to read pages that need "
        "JavaScript. open and read return the text plus numbered things to click or type into.",
        {"action": {"type": "string", "enum": ["open", "read", "click", "type", "key", "screenshot", "console", "js"]},
         "url": S("open: a web address, localhost:3000, or an .html file in the project"), "ref": I("click, type: the number of the thing"),
         "text": S("type: what to type. screenshot: what to look for"), "key": S("key: Enter, Tab, Escape, ArrowDown... With type, Enter presses it after"),
         "code": S("js: JavaScript to run in the page; its value is returned")}, ["action"])),
}

SUBAGENT_TOOLS = ["read_file", "list_dir", "glob", "grep", "web_search", "web_fetch", "reference", "view_image"]


def available(root: str) -> list[str]:
    """The built-in tools that make sense in this session."""
    hidden = {"skill": not skills.active(root), "browser": not browser.available()}
    return [n for n in TOOLS if not hidden.get(n)]


def schemas(names=None):
    return [TOOLS[n][2] for n in (names or TOOLS)]


SCHEMA_CHARS = len(json.dumps(schemas()))     # sent with every request, so it counts toward the context


def _is_mcp(name):
    return name == "mcp" or name.startswith("mcp__")


def can_repeat(name) -> bool:
    """Tools whose answer can change between two identical calls."""
    return name in ("job", "browser", "todo") or _is_mcp(name)


def risk(name, args=None):
    """read and net run freely, edit and exec ask first (depending on the mode)."""
    if name == "browser":           # looking is free anywhere, and so is trying out a page on this PC
        acts = (args or {}).get("action") in ("click", "type", "key", "js")
        return "exec" if acts and not browser.is_local(browser.current()) else "net"
    if name == "mcp" and (args or {}).get("args") is None:
        return "read"               # only asks what a tool needs
    return TOOLS[name][1] if name in TOOLS else "exec"


def permission_name(name, args) -> str:
    """What "always allow" covers: one MCP tool, one website, or one of Haze Code's own tools."""
    if name == "browser":
        return "browser on " + (urlparse(browser.current()).hostname or "this page")
    if name == "mcp":
        return f"mcp__{args.get('server')}__{args.get('tool')}"
    return name


def run(ctx, name, args: dict) -> Result:
    if name not in TOOLS and not _is_mcp(name):
        return Result(f"Unknown tool {name!r}. Available: {', '.join(available(ctx.session.root))}", name, ok=False)
    try:
        return _mcp(ctx, name, args) if _is_mcp(name) else TOOLS[name][0](ctx, **args)
    except TypeError as e:
        return Result(f"Bad arguments for {name}: {e}", name, ok=False)
    except ToolError as e:
        return Result(f"Error: {e}", str(e)[:100], ok=False)
    except Exception as e:
        return Result(f"Error in {name}: {type(e).__name__}: {e}", f"{type(e).__name__}", ok=False)


def describe_call(name, args) -> str:
    a = args or {}
    if name in ("read_file", "write_file", "edit_file", "view_image"):
        return a.get("path", "")
    if name == "shell":
        return a.get("command", "")
    if name in ("glob",):
        return a.get("pattern", "")
    if name == "grep":
        return f"/{a.get('pattern', '')}/" + (f" in {a['path']}" if a.get("path") else "")
    if name == "web_search":
        return a.get("query", "")
    if name == "web_fetch":
        return a.get("url", "") + (f"  (focus: {a['focus']})" if a.get("focus") else "")
    if name == "reference":
        return a.get("path") or a.get("query") or "index"
    if name == "task":
        return (a.get("prompt") or "")[:100]
    if name == "todo":
        return f"{len(a.get('items') or a.get('updates') or [])} steps"
    if name in ("list_dir", "job", "skill"):
        return str(a.get("path") or a.get("name") or " ".join(str(a[k]) for k in ("action", "id") if a.get(k)) or ".")
    if name == "browser":
        return " ".join(str(x) for x in (a.get("action"), a.get("url"), a.get("ref") and f"[{a['ref']}]", a.get("key"),
                                         (a.get("text") or a.get("code") or "")[:80]) if x)
    if name == "mcp":
        return f"{a.get('server')}: {a.get('tool')} {json.dumps(a.get('args') or {})[:80]}"
    return json.dumps(a)[:100]
