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


answered = len(F) > 80
check("no file changed", answered and files(ORIG) == files(ROOT))
check("retries 429", has(r"\b429\b"))
check("retries 5xx", has(r"\b5xx\b", r"\b5\d\d\b", r">= ?500", r"server errors?"))
check("retries network errors", has(r"network", r"connection (error|fail|problem)", r"(send|request) (throws|errors|fails|rejects)", r"thrown", r"exception", r"timeouts?"))
check("5 attempts", has(r"\b(5|five) (total )?(attempts|tries|deliveries|sends)", r"max ?attempts\D{0,20}\b5\b", r"(attempts?|tries)\D{0,25}\b(5|five)\b", r"\b(4|four) retries"))
check("500 ms base, doubling", has(r"\b500 ?-?(ms|millisec)", r"\b0\.5 ?s", r"half a second", r"base ?delay\D{0,20}500", r"\b500 ?(×|\*|x) ?2", r"\b500,? ?(ms)?,? ?(1,?000|1 ?s)\b") and has(r"doubl", r"exponential", r"2 ?\^", r"2 ?\*\* ?", r"1000? ?ms,? (then )?2000", r"\b1 ?s, 2 ?s"))
check("capped at 30 s", has(r"\b30 ?-?(s\b|sec)", r"\b30000\b", r"thirty sec"))
check("jitter 20%", has(r"\b20 ?%", r"jitter\D{0,20}0\.2", r"0\.2\D{0,20}jitter", r"20 percent"))
check("bug: Retry-After in seconds is read as milliseconds", has(r"retry[- ]?after") and has(r"seconds?\b[^.]{0,120}(milli|\bms\b)", r"(milli\w*|\bms\b)[^.]{0,120}seconds?\b", r"(multipl\w+|times|\*) ?(it )?(by )?1000", r"1000 ?(x|times) too"))

done()
