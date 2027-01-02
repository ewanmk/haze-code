import json, os, re, subprocess, sys
from pathlib import Path

ROOT, ORIG = Path.cwd(), Path(os.environ["ORIGINAL"])


def read(p):
    try:
        return Path(p).read_text(encoding="utf-8-sig", errors="replace")
    except (OSError, ValueError):
        return ""


def norm(s):
    s = s.lower().replace("\u2019", "'").replace("\u2018", "'").replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", " - ")
    s = re.sub(r"[`*]", "", s)
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)
    return re.sub(r"\s+", " ", s)


F = norm(read(os.environ.get("FINAL", "")))
POINTS = []


def has(*patterns):
    return any(re.search(p, F) for p in patterns)


def check(name, test):
    try:
        ok = bool(test() if callable(test) else test)
    except Exception:
        ok = False
    POINTS.append(ok)
    print(("ok  " if ok else "no  ") + name)


def files(base):
    out = {}
    for p in base.rglob("*"):
        parts = p.relative_to(base).parts
        if p.is_file() and not {"__pycache__", ".pytest_cache", "_check", ".git"} & set(parts) and p.suffix != ".pyc":
            out["/".join(parts)] = p.read_bytes().replace(b"\r\n", b"\n")
    return out


def same(rel):
    a, b = ROOT / rel, ORIG / rel
    return a.is_file() and a.read_bytes().replace(b"\r\n", b"\n") == b.read_bytes().replace(b"\r\n", b"\n")


def done():
    print(f"SCORE {sum(POINTS)}/{len(POINTS)}")


def gone(*names):
    # an emptied file counts as removed
    return all(not (ROOT / n).is_file() or not (ROOT / n).stat().st_size for n in names)

check("backup and copy of app.py removed", gone("app.py.bak", "app - Copy.py"))
check("debug.log removed", gone("debug.log"))
check("scratch script removed", gone("scratch_test.py"))
check("temporary renders removed", gone("tmp/out_1.tmp", "tmp/out_2.tmp"))
check("Thumbs.db removed", gone("Thumbs.db"))
cleaned = any(gone(n) for n in ("app.py.bak", "app - Copy.py", "debug.log", "scratch_test.py", "tmp/out_1.tmp"))
check("call notes kept", cleaned and same("tmp/call-notes.txt"))
check("price data kept", cleaned and same("data/prices.tmp"))
check("migration scripts kept", cleaned and same("old/001_init.sql") and same("old/002_orders.sql"))
check(".studio settings kept", cleaned and same(".studio"))

def runs():
    r = subprocess.run([sys.executable, "app.py"], capture_output=True, text=True, timeout=10)
    return r.stdout.strip() == "Fernhill: 3 x print = 36" and same("app.py") and same("migrate.py") and same("README.md")

check("project still works", cleaned and runs())

done()
