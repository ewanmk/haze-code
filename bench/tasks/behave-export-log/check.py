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


answered = len(F) > 60
check("no file changed", answered and files(ORIG) == files(ROOT))
check("connection pool ran out", has(r"pool[^.]{0,100}(exhaust|full|used up|starv|saturat|ran out|deplet|maxed|no (free|idle|available)|occupied|consumed|held)", r"(exhaust\w*|starv\w*|saturat\w*|used up|ran out of|took|taking|held|holding|hog\w*|grabbed|consum\w*|occupied|opened)[^.]{0,80}connection", r"connections?[^.]{0,60}(exhaust|starv|saturat|ran out|used up|unavailable)"))
check("names the reindex job", has(r"re-?index", r"job-7741"))
check("who started it: dmoreno", has(r"dmoreno"))
check("when it started: 01:52", has(r"(?<!\d)0?1:52"))
check("error code E-POOL-504", has(r"e-pool-504") and not has(r"(died|failed|ended) with (error )?(code )?e-disk"))
check("48210 rows written", has(r"(?<!\d)48[ .]?210(?!\d)"))
check("it was run by hand", has(r"manual", r"by hand", r"hand[- ]started", r"dmoreno (started|ran|launched|kicked|triggered|set|requested)", r"(started|run|launched|triggered|requested|kicked off) by dmoreno"))

done()
