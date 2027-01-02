"""The agent's tools. Every result is capped so one call can't flood the context."""
import base64
import difflib
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from collections import Counter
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
    path = Path(ctx.session.root) / p           # an absolute p stays as it is
    if not path.exists() and (Path(ctx.cwd) / p).exists():
        path = Path(ctx.cwd) / p                # meant from the folder the shell is in
    return path.resolve()


def is_haze_file(ctx, p: str) -> bool:
    """Whether a path leads into Haze Code's own folder. Files there decide what runs without asking: hooks and MCP servers."""
    try:
        return any(f.exists() and os.path.samefile(f, config.HOME) for f in resolve(ctx, p).parents)
    except (OSError, ValueError):
        return True


def rel(ctx, path: Path) -> str:
    try:
        return str(path.relative_to(ctx.session.root))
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
    roomy = ctx.session.ctx_limit() >= 100_000               # a big context can take a big file in one go
    limit = max(1, min(int(limit or 250), 2000 if roomy else 600))
    chunk = lines[offset - 1: offset - 1 + limit]
    width = len(str(offset + len(chunk)))
    shown, used = [], 0
    for i, l in enumerate(chunk, offset):
        row = f"{i:>{width}}| {l[:400]}{' [line cut]' if len(l) > 400 else ''}"
        used += len(row) + 1
        if used > MAX_RESULT * (4 if roomy and limit > 600 else 1) - 300:      # stop on a whole line, so the header below stays true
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
    p = resolve(ctx, path or ".")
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
    name = rel(ctx, p)
    if not rows:
        return Result(f"{p} is empty. {overview(str(p)).partition('say so.')[2].strip()}", f"{name} · empty")
    return Result(f"{p}\n" + "\n".join(rows) + (f"\n[{left} more; list a subfolder]" if left else ""), f"{name} · {len(rows)} entries")


def _check_fresh(ctx, p: Path):
    key = str(p).lower()
    if key not in ctx.files_read:
        raise ToolError(f"Read {rel(ctx, p)} with read_file before editing it, so the edit is based on its real contents.")
    if abs(p.stat().st_mtime - ctx.files_read[key]) > 0.01:
        raise ToolError(f"{rel(ctx, p)} changed since you read it. Read it again first.")


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _undo(path: Path, before: bytes | None) -> dict:
    return {"path": str(path), "before": None if before is None else base64.b64encode(before).decode(),
            "after": fingerprint(path)}


def undo_edit(undo: dict) -> str:
    """Put a file back to how it was before one edit. Refuses if anything changed it since."""
    p = Path(undo["path"])
    if not p.is_file() or fingerprint(p) != undo["after"]:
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


_TYPED = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": "'", "\u201d": "'", '"': "'", "\u2013": "-", "\u2014": "-"})


def _plain(line: str) -> str:
    """A line without what an edit may get wrong: its indent, runs of spaces, and which quotes and dashes it uses."""
    return re.sub(r"\s+", " ", line.strip().translate(_TYPED))


def _indent(line: str) -> str:
    return line[:len(line) - len(line.lstrip())]


def _depth(line: str) -> int:
    return len(_indent(line).expandtabs(4))


def _file_step(src: str) -> int:
    """How much deeper one level is in this file: the most common step from a line to the next deeper one."""
    deep = [_depth(l) for l in src.split("\n") if l.strip()]
    steps = Counter(b - a for a, b in zip(deep, deep[1:]) if b > a)
    return steps.most_common(1)[0][0] if steps else 4


def _refit(src: str, block: list[str], want: list[str], new: str) -> str | None:
    """`new`, indented the way the file is. Lines the edit doesn't change stay exactly as they are in the file.
    None if the blocks are nested differently, or if it isn't certain how deep each new line belongs."""
    there, asked, lines = [_depth(l) for l in block], [_depth(l) for l in want], new.split("\n")
    depth = {n: _depth(l) for n, l in enumerate(lines) if l.strip()}
    if asked != there and depth:
        step, unit = (math.gcd(*(d - ds[0] for d in ds)) for ds in (there, asked))
        if bool(step) != bool(unit) or any((t - there[0]) * unit != (a - asked[0]) * step for t, a in zip(there, asked)):
            return None
        # Is the new text indented like old_string, or already like the file? The lines that stay show it, or else its first line.
        kept = [(d, [(a, t) for w, a, t in zip(want, asked, there) if _plain(w) == _plain(lines[n])]) for n, d in depth.items()]
        for spots in [k for k in kept if k[1]], [(depth[min(depth)], [(asked[0], there[0])])]:
            like_old = all(any(d == a for a, _ in s) for d, s in spots)
            like_file = all(any(d == t for _, t in s) for d, s in spots)
            if spots and (like_old or like_file):
                break
        moves = {d - asked[0] for d in depth.values()}
        size = math.gcd(*moves)
        if like_old and like_file and unit:             # both, so the size of its steps decides
            like_old, like_file = size == unit, size == step
        if like_old == like_file and (size or not like_old):
            return None
        if like_old:
            if not unit and size:                       # one level deep, so old_string doesn't show how big its steps are
                step = _file_step(src)
                unit = step if size == step else size
                if unit != step and asked[0] * step != there[0] * unit:
                    return None
            if any(m * step % (unit or 1) for m in moves):
                return None
            depth = {n: there[0] + (d - asked[0]) * step // (unit or 1) for n, d in depth.items()}
            if min(depth.values()) < 0:
                return None
    tabs = src.count("\n\t") > src.count("\n  ")
    same = {(_plain(l), t): l for l, t in zip(block, there)}
    for n, d in depth.items():
        if (_plain(lines[n]), d) in same:
            lines[n] = same[_plain(lines[n]), d]
        elif d != _depth(lines[n]) or tabs != ("\t" in _indent(lines[n])):
            lines[n] = ("\t" * (d // 4) + " " * (d % 4) if tabs else " " * d) + lines[n].lstrip()
    return "\n".join(lines)


def _find_lines(src: str, old: str, new: str):
    """The one block with the same lines as `old`, apart from blank lines, indentation, spacing and quotes.
    Returns (start, end, the replacement made to fit), else None."""
    want, lines = [l for l in old.split("\n") if l.strip()], src.split("\n")
    full = [i for i, l in enumerate(lines) if l.strip()]
    if not want:
        return None
    for key in (str.rstrip, str.strip, _plain):                 # the closest kind of match wins
        have, goal = [key(lines[i]) for i in full], [key(l) for l in want]
        hits = [k for k in range(len(full) - len(want) + 1) if have[k] == goal[0] and have[k:k + len(want)] == goal]
        if hits:
            break
    while old[:1] == new[:1] == "\n":
        old, new = old[1:], new[1:]
    while old[-1:] == new[-1:] == "\n":
        old, new = old[:-1], new[:-1]
    found = []
    for k in hits:
        block, goal, text = [lines[i] for i in full[k:k + len(want)]], want, new
        start = sum(len(l) + 1 for l in lines[:full[k]])
        end = start + len("\n".join(lines[full[k]:full[k + len(want) - 1] + 1]))
        if len(want) > 1 and _indent(block[0]) and not _indent(want[0]) and [_depth(l) for l in want[1:]] == [_depth(l) for l in block[1:]]:
            goal = [_indent(block[0]) + want[0]] + want[1:]         # only the first line came without its indent
            if new.strip() and new[0] not in " \t\n":
                top = _plain(new.split("\n")[0])
                text = _indent(next((b for w, b in zip(want, block) if _plain(w) == top), block[0])) + new
        text = _refit(src, block, goal, text)
        if text is not None and text != src[start:end]:
            found.append((start, end + (old[-1:] == "\n" and end < len(src)), text))
    return found[0] if len(found) == 1 == len(hits) else None


def _find_part(src: str, old: str, new: str):
    """The one place that reads like `old`, which may start and end in the middle of a line. Only spacing inside a line
    and the kind of quotes and dashes may differ."""
    def piece(m):
        t = m.group()
        if t[0] == "\n" or not m.string[:m.start()]:
            return r"[ \t]*" * (t[0] == "\n") + re.escape(t)     # line breaks and the indent after them have to be right
        if t[0].isalnum() or t[0] not in " \t\u00a0-" and t.translate(_TYPED) == t and t != "'":
            return re.escape(t)
        return r"[ \t\u00a0]+" if t.isspace() else "['\"\u2018\u2019\u201c\u201d]" if t.translate(_TYPED) == "'" else "[-\u2013\u2014]"
    rx = re.sub(r"(?s)\n\s*|[ \t\u00a0]+|['\"\u2018\u2019\u201c\u201d]|[-\u2013\u2014]|[^\s'\"\u2018\u2019\u201c\u201d\u2013\u2014-]+", piece, old)
    hits = list(re.finditer(rx, src)) if old.strip() else []
    return (hits[0].start(), hits[0].end(), new) if len(hits) == 1 else None


def _closest(src: str, old: str) -> str:
    """The part of the file most like `old`, numbered, so that the next try can copy it without another read."""
    lines, want = src.splitlines(), [_plain(l) for l in old.strip().splitlines()][:30]
    if not want or not lines or len(lines) > 20_000:
        return ""
    have = [_plain(l) for l in lines]
    near = {w: {c: difflib.SequenceMatcher(None, w, c).ratio() for c in difflib.get_close_matches(w, set(have) - {""}, 3, 0.6)} for w in set(want) if w}
    score = lambda i: sum(near.get(w, {}).get(have[i + n], 0) for n, w in enumerate(want) if i + n < len(have))     # noqa: E731
    best = max(range(len(lines)), key=score)
    if not score(best):
        return ""
    return " The closest place reads:\n" + "\n".join(f"{i}| {lines[i - 1][:300]}" for i in range(
        max(1, best), min(len(lines), best + len(want) + 2) + 1)) + "\nCopy the text exactly."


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
            spot = _find_lines(src, old, new) or _find_part(src, old, new)
            if not spot:
                raise ToolError(f"{which}old_string was not found.{nothing}{_closest(src, old)}")
            start, end, new = spot
            src, made = src[:start] + new + src[end:], made + 1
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


def make_diff(a: str, b: str, name: str, other="") -> str:
    name, other = name.replace("\\", "/"), (other or name).replace("\\", "/")
    d = difflib.unified_diff(a.replace("\r\n", "\n").splitlines(), b.replace("\r\n", "\n").splitlines(),
                             f"a/{name}", f"b/{other}", n=2, lineterm="")
    lines = list(d)
    if len(lines) > 400:
        lines = lines[:400] + [f"... {len(lines) - 400} more diff lines"]
    return "\n".join(lines)


def diff(ctx, path="", other=""):
    """What this session changed, or how two files differ."""
    if other:
        if not path:
            raise ToolError("Give both files: path and other.")
        a, b = resolve(ctx, path), resolve(ctx, other)
        for p in (a, b):
            if not p.is_file() or _is_binary(p):
                raise ToolError(f"{rel(ctx, p)} is not a text file.")
        text = make_diff(read_text(a)[0], read_text(b)[0], rel(ctx, a), rel(ctx, b))
        return Result(clip(text) if text else "The two files are the same.", f"{a.name} · {b.name}", diff=text)
    first = ctx.session.originals()
    if path:
        first = {k: v for k, v in first.items() if k.lower() == str(resolve(ctx, path)).lower()}
    parts = []
    for p, before in first.items():
        old = base64.b64decode(before).decode("utf-8-sig", "replace") if before is not None else ""
        parts.append(make_diff(old, read_text(Path(p))[0] if Path(p).is_file() else "", rel(ctx, Path(p))))
    text = "\n".join(x for x in parts if x)
    if not text:
        return Result("No changes: nothing you edited in this session is different now. For changes by commands or the user, try git diff.", "no changes")
    return Result(clip(text), f"{len(parts)} file{'s' * (len(parts) != 1)} changed", diff=text)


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
    root = resolve(ctx, path or ".")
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
    root = resolve(ctx, path or ".")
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


def _find_bash() -> str:
    """Git for Windows brings a bash with the usual Linux commands. (The bash in System32 is WSL, another machine.)"""
    git = shutil.which("git")
    spots = [Path(git).resolve().parents[n] / "bin" / "bash.exe" for n in (1, 2) if len(Path(git).resolve().parents) > n] if git else []
    spots += [Path(os.environ.get(v, "")) / "Git" / "bin" / "bash.exe" for v in ("ProgramFiles", "LOCALAPPDATA") if os.environ.get(v)]
    return next((str(p) for p in spots if p.is_file()), "")


BASH = _find_bash()


def _inside(path: str, folder: str) -> bool:
    return Path(path).resolve().is_relative_to(Path(folder).resolve())


_HEREDOC = re.compile(r"^([ \t]*[^\n|<>;&]+?)[ \t]*<<-?[ \t]*(['\"]?)(\w+)\2[ \t]*\n(.*?)\n\3[ \t]*$", re.S | re.M)


def _heredocs(command: str) -> str:
    """python - <<'EOF' is what models know from Linux. PowerShell can do the same, only written differently."""
    return _HEREDOC.sub(lambda m: m[0] if "\n'@" in "\n" + m[4] else f"@'\n{m[4]}\n'@ | {m[1].strip()}", command)


def shell(ctx, command, timeout=120, background=False, bash=False):
    timeout = max(1, min(int(timeout or 120), 600))
    if bash and not BASH:
        raise ToolError("There is no bash on this PC. Use PowerShell.")
    cwd = ctx.cwd.replace("'", "''")
    command = command if bash else _heredocs(command)
    # In a function, so that an error message names "shell" instead of quoting this whole script. The command starts on line 2.
    script = (f"function shell {{\n{command}\n;$__ok=$?}}\n"
              "$ProgressPreference='SilentlyContinue';$__ok=$true;"
              "[Console]::OutputEncoding=[Text.Encoding]::UTF8;$OutputEncoding=[Text.Encoding]::UTF8;"
              f"Set-Location -LiteralPath '{cwd}'\n"
              ". shell\n"
              # exit code of the last statement; 5.1 flags any native stderr as failure, so check for that
              "$__c=if($__ok){0}elseif($LASTEXITCODE){$LASTEXITCODE}"
              "elseif($Error.Count -and $Error[0].FullyQualifiedErrorId -like 'NativeCommandError*'){0}else{1};"
              f"Write-Output \"`n{END}$__c|$((Get-Location).Path)\"")
    args = [_shell_exe(), "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned"]
    if len(script) < 24_000:
        args += ["-Command", script]
    else:                                   # longer than Windows lets a command line be
        f = config.CACHE / f"cmd-{hashlib.sha256(script.encode()).hexdigest()[:12]}.ps1"
        f.write_text(script, encoding="utf-8-sig")
        args += ["-File", str(f)]
    if bash:
        script = f"{command}\n__c=$?; echo; echo \"{END}$__c|$(pwd -W)\""
        args = [BASH, "-c", script]
        if len(script) >= 24_000:
            f = config.CACHE / f"cmd-{hashlib.sha256(script.encode()).hexdigest()[:12]}.sh"
            f.write_text(script, encoding="utf-8", newline="\n")
            args = [BASH, str(f)]
    # Python would print in the old Windows code page and fail at an emoji, and hold its output back: late, out of order with errors, lost at a timeout
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", **ctx.env}
    if background:
        jid = uuid.uuid4().hex[:4]
        log = config.LOGS / f"bg-{jid}.log"
        with open(log, "w", encoding="utf-8") as fh:
            p = subprocess.Popen(args, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 creationflags=NO_WINDOW, cwd=ctx.cwd, env=env)
        _jobs[jid] = {"proc": p, "log": log, "command": command, "read": 0, "session": ctx.session.id}
        ctx.emit("console", {"text": f"[background job {jid}] {command}\n"})
        out, state = _job_news(jid, 2.5)
        return Result(f"Started background job {jid} ({state}). First output:\n{clip(out, 3000) or '(none yet)'}\n"
                      f"Read more later with job(id=\"{jid}\"), stop it with job(id=\"{jid}\", action=\"stop\").",
                      f"job {jid} · {command.strip().splitlines()[0][:60]}")
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         creationflags=NO_WINDOW, cwd=ctx.cwd, env=env)
    ctx.running.append(p)
    ctx.emit("console", {"text": f"\n{'$' if bash else _prompt_label(ctx)} {command}\n", "cmd": True})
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
    newcwd = os.path.normpath(newcwd) if newcwd else ""
    moved = ""
    if newcwd and os.path.isdir(newcwd) and newcwd.lower() != ctx.cwd.lower():
        root = ctx.session.root
        home = root if _inside(ctx.cwd, root) else ctx.cwd      # the user can choose a folder elsewhere with /cwd
        ctx.cwd = newcwd if _inside(newcwd, root) or _inside(newcwd, home) else home
        moved = (f"\n[The next command starts in {'the project folder' if ctx.cwd.lower() == root.lower() else ctx.cwd}"
                 + ("" if ctx.cwd == newcwd else f" again, not in {newcwd}") + "]")
    out = "".join(lines).strip("\n")
    if code is None:
        code = p.returncode if p.returncode is not None else -1
    status = f"exit {code}" + (f", timed out after {timeout}s (use background=true for servers/watchers)" if timed_out else "")
    ctx.emit("console", {"text": f"[{status}]\n", "status": True})
    body = clip(out, what="command output") if out else "(no output)"
    return Result(f"{body}\n[{status}]{moved}", f"{command.strip().splitlines()[0][:80]} · {status}", display=out or "(no output)",
                  ok=(code == 0 and not timed_out))


def session_jobs(sid: str) -> dict[str, str]:
    """The background jobs a session started that are still running."""
    return {k: j["command"].strip().splitlines()[0][:100] for k, j in _jobs.items() if j["session"] == sid and j["proc"].poll() is None}


def _job_news(jid, wait=0.0, until="") -> tuple[str, str]:
    """(output the model hasn't seen yet, "running" or "exit N"). Waits up to `wait` seconds for some to arrive, or for `until`."""
    j, end = _jobs[jid], time.time() + wait
    while True:
        done = j["proc"].poll()
        with open(j["log"], "rb") as f:
            f.seek(j["read"])
            raw = f.read()
        if (until.lower() in raw.decode("utf-8", "replace").lower() if until else raw.strip()) or done is not None or time.time() > end:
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


def job(ctx, id="", action="read", wait=0, until=""):
    if not id:
        rows = [f"{k}  {'running' if j['proc'].poll() is None else 'finished'}  {j['command'].strip().splitlines()[0][:100]}"
                for k, j in _jobs.items()]
        return Result("\n".join(rows) or "No background jobs.", f"{len(rows)} jobs")
    if id not in _jobs:
        raise ToolError(f"No job {id!r}. Jobs: {', '.join(_jobs) or 'none'}. They keep running between messages, but stop when Haze Code closes.")
    if action == "stop":
        kill_tree(_jobs[id]["proc"].pid)
        out, _ = _job_news(id, 1)
        return Result(f"Stopped job {id}." + (f" Last output:\n{clip(out, 3000)}" if out else ""), f"{id} · stopped")
    out, state = _job_news(id, max(0, min(float(wait or (60 if until else 0)), 60)), until)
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


def web_fetch(ctx, url, focus="", page=1, find=""):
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
    if find:
        count, places = web.find_text(text, find, budget, budget)
        return Result(f"{title}\n{doc['url']}\n" + (f"[{find!r} is on the page {count} time{'s' * (count != 1)}; page=N reads everything around one]\n\n{places}"
                      if count else f"{find!r} isn't on the page ({len(text):,} characters). Try a shorter piece of it, or focus."), f"{url} · {count} found")
    links = web.pick_links(doc.get("links") or [], focus)
    body = web.focus_chunks(text, focus, budget) if focus and len(text) > budget else ""
    if body:
        note = f"[passages about {focus!r}, from {len(text):,} characters; page=1 reads it from the top, find='...' looks for exact words]"
    else:
        page = max(1, int(page or 1))
        pages = (len(text) + budget - 1) // budget
        body = text[(page - 1) * budget: page * budget]
        note = ("" if not focus or len(text) <= budget else f"[nothing on the page matched {focus!r}] ") + f"[page {page}/{pages}" + (
            f"; page={page + 1} for more, or focus='...' for just the relevant parts]" if page < pages else "]")
    more = "\n\nLinks on the page:\n" + "\n".join(f"- {t}: {u}" for t, u in links) if links else ""
    return Result(f"{title}\n{doc['url']}\n{note}\n\n{body}{more}", f"{url} · {len(body):,} chars")


BROWSER_ACTIONS = ["open", "read", "click", "type", "key", "hover", "scroll", "wait", "back", "forward", "reload", "size", "screenshot", "console",
                   "network", "js"]


def browse(ctx, action, url="", ref=None, text="", key="", code=""):
    if not browser.available():
        raise ToolError("The browser pane only exists in Haze Code's own window.")
    try:
        if action == "open":
            return Result(browser.open_page(url, ctx.session.root), url)
        if action == "read":
            return Result(browser.read(8000), "read the page")
        if action == "click":
            return Result(browser.click(ref), f"clicked [{ref}]")
        if action == "type":
            return Result(browser.type_text(ref, text, enter=key == "Enter", root=ctx.session.root), f"typed in [{ref}]")
        if action == "hover":
            return Result(browser.hover(ref), f"pointed at [{ref}]")
        if action == "scroll":
            return Result(browser.scroll(text, ref), f"scrolled to [{ref}]" if ref else f"scrolled {text or 'down'}")
        if action == "wait":
            return Result(browser.wait_for(text), f"waited for {text}")
        if action in ("back", "forward", "reload"):
            return Result(browser.go(action), action)
        if action == "size":
            return Result(browser.size(text), f"size {text or 'normal'}")
        if action == "network":
            return Result(clip(browser.network()), "network requests")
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
    raise ToolError(f"action must be one of: {', '.join(BROWSER_ACTIONS)}")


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


def ask_user(ctx, question, options=None, multiple=False):
    if not str(question or "").strip():
        raise ToolError("question is required")
    if not isinstance(options or [], list) or len(options or []) > 6:
        raise ToolError("options must be a list of 2 to 6 answers, each with a label.")
    rows = {}
    for o in options or []:
        o = o if isinstance(o, dict) else {"label": o}
        label = str(o.get("label") or "").strip()[:120]
        if label:
            rows.setdefault(label, {"label": label, "about": str(o.get("about") or "").strip()[:300]})
    decision, answer = ctx.ask({"question": str(question).strip()[:1500], "options": list(rows.values()), "multiple": bool(multiple) and len(rows) > 1})
    if decision is None:
        return Result("The user stopped the run instead of answering.", ok=False)
    if decision != "answer" or not answer:
        return Result("The user skipped this question. Choose what you think is best, go on, and say at the end what you chose.", "Skipped")
    return Result(f"The user answered: {answer}", answer[:500])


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
        "Read a text file with line numbers. Also shows an image file.",
        {"path": S("File path, relative to the project or absolute"), "offset": I("First line, default 1"),
         "limit": I("Lines to read, default 250, max 600, or 2000 with a large context")}, ["path"])),
    "write_file": (write_file, "edit", _fn("write_file",
        "Create a new file or replace a whole file. For changes to an existing file prefer edit_file.",
        {"path": S("File path"), "content": S("Full file content")}, ["path", "content"])),
    "edit_file": (edit_file, "edit", _fn("edit_file",
        "Replace unique text in a file you have read. Copy old_string from read_file output, without the line-number prefix; "
        "different indentation, runs of spaces and quote style are forgiven. "
        "For several changes to one file, send them all at once in edits; either all are made or none.",
        {"path": S("File path"), "old_string": S("Existing text"), "new_string": S("Replacement text"),
         "replace_all": B("Replace every occurrence"),
         "edits": {"type": "array", "description": "Several changes, made in order, instead of old_string/new_string", "items": {
             "type": "object", "properties": {"old_string": {"type": "string"}, "new_string": {"type": "string"},
                                              "replace_all": {"type": "boolean"}}, "required": ["old_string", "new_string"]}}}, ["path"])),
    "diff": (diff, "read", _fn("diff",
        "Show what you changed in this session, compared with how the files were before, or compare two files.",
        {"path": S("Only this file"), "other": S("Compare path with this file instead")}, [])),
    "list_dir": (list_dir, "read", _fn("list_dir",
        "Show a folder as a tree with file sizes. The quickest way to see what is in a project.",
        {"path": S("Folder, default the project root"), "depth": I("Levels to open, default 2, max 5")}, [])),
    "glob": (glob_files, "read", _fn("glob",
        "Find files by name pattern, newest first. Examples: **/*.tsx, src/**/*.{js,css}",
        {"pattern": S("Glob pattern"), "path": S("Folder to search, default project root")}, ["pattern"])),
    "grep": (grep, "read", _fn("grep",
        "Search file contents with a regex; a|b finds either. Returns path:line:text.",
        {"pattern": S("Regular expression"), "path": S("File or folder, default project root"),
         "glob": S("Only files matching this, e.g. *.py"), "ignore_case": B("Case-insensitive"),
         "files_only": B("List matching files only")}, ["pattern"])),
    "shell": (shell, "exec", _fn("shell",
        "Run a PowerShell command in the project folder and return its output: any program, script, test or code (python -c, node -e), git, "
        "or a look at the PC such as Get-Process. Not interactive. Use background=true for servers and watchers.",
        {"command": S("The command"), **({"bash": B("Run it in bash instead, for Linux-style commands")} if BASH else {}), "timeout": I("Seconds, default 120, max 600"),
         "background": B("Keep it running and return right away with a job id")}, ["command"])),
    "job": (job, "read", _fn("job",
        "Background jobs started with shell(background=true): read the output that is new since last time, or stop one. No id lists them.",
        {"id": S("Job id"), "action": {"type": "string", "enum": ["read", "stop"]},
         "wait": I("Seconds to wait for new output, default 0, max 60"), "until": S("Wait for this text, e.g. 'ready' or 'compiled'")}, [])),
    "web_search": (web_search, "net", _fn("web_search",
        "Search the whole web. Returns titles, URLs, dates and excerpts.",
        {"query": S("What you want to know, in plain words"),
         "also": {"type": "array", "items": {"type": "string"}, "description": "1-3 other keyword searches for the same thing, 3-6 words each"},
         "recent": {"type": "string", "enum": ["day", "week", "month", "year"], "description": "Only pages this new"},
         "site": S("Only this website, e.g. docs.python.org")}, ["query"])),
    "web_fetch": (web_fetch, "net", _fn("web_fetch",
        "Read a web page as text. Pass focus to get only the passages about that topic, or find to look for exact words.",
        {"url": S("http(s) URL"), "focus": S("What you need from the page"), "find": S("Exact words, e.g. a setting's name"),
         "page": I("Page number for long documents")},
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
        {"items": {"type": "array", "description": "The whole plan, to start or replace it: one short line per step", "items": {"type": "string"}},
         "updates": {"type": "array", "description": "Changed steps only", "items": {"type": "object", "properties": {
             "step": I("Step number, from 1"), "status": _STATUS, "text": {"type": "string"}}, "required": ["step"]}}}, [])),
    "ask_user": (ask_user, "read", _fn("ask_user",
        "Ask the user one question and wait for the answer. They see your options as buttons and can also type their own answer. Use it when the "
        "choice is really theirs and changes what you do next. Don't use it for what you can look up, or to ask if you may go on.",
        {"question": S("The question, understandable on its own"),
         "options": {"type": "array", "description": "2 to 6 answers, the one you'd pick first. Leave out 'Other'", "items": {
             "type": "object", "properties": {"label": S("The answer in 1-6 words"), "about": S("One short line: what it means or costs")}, "required": ["label"]}},
         "multiple": B("They may pick several")}, ["question", "options"])),
    "task": (task, "read", _fn("task",
        "Hand a self-contained research question to a sub-agent with a fresh context (read-only tools). "
        "Use it for broad searches so their noise stays out of your context. Returns its short report.",
        {"prompt": S("Full instructions; the sub-agent sees nothing else")}, ["prompt"])),
    "skill": (skill, "read", _fn("skill",
        "Load one of the skills listed in your instructions, before starting work it covers.", {"name": S("Skill name")}, ["name"])),
    "browser": (browse, "net", _fn("browser",
        "A real browser next to the chat, which the user sees too. Use it to test web pages you build and to read pages that need "
        "JavaScript. open and read return the text plus numbered things to click or type into.",
        {"action": {"type": "string", "enum": BROWSER_ACTIONS},
         "url": S("open: a web address, localhost:3000, or an .html file in the project"), "ref": I("click, type, hover, scroll: the number of the thing"),
         "text": S("type: what to type, an option to pick, or a project file to upload. scroll: down, up, top or bottom. wait: text that should "
                   "appear. size: phone, tablet, 1280x800 or normal. screenshot: what to look for"), "key": S("key: Enter, Tab, Escape, ArrowDown... With type, Enter presses it after"),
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
    return name in ("job", "browser", "todo", "diff") or _is_mcp(name)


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
        return a.get("url", "") + "".join(f"  ({k}: {a[k]})" for k in ("focus", "find") if a.get(k))
    if name == "reference":
        return a.get("path") or a.get("query") or "index"
    if name == "task":
        return (a.get("prompt") or "")[:100]
    if name == "ask_user":
        return str(a.get("question") or "")
    if name == "todo":
        return f"{len(a.get('items') or a.get('updates') or [])} steps"
    if name == "diff":
        return " and ".join(a[k] for k in ("path", "other") if a.get(k)) or "this session's changes"
    if name in ("list_dir", "job", "skill"):
        return str(a.get("path") or a.get("name") or " ".join(str(a[k]) for k in ("action", "id") if a.get(k)) or ".")
    if name == "browser":
        return " ".join(str(x) for x in (a.get("action"), a.get("url"), a.get("ref") and f"[{a['ref']}]", a.get("key"),
                                         (a.get("text") or a.get("code") or "")[:80]) if x)
    if name == "mcp":
        return f"{a.get('server')}: {a.get('tool')} {json.dumps(a.get('args') or {})[:80]}"
    return json.dumps(a)[:100]
