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


try:
    inc = json.loads(read("incident.json"))
    inc = inc[0] if isinstance(inc, list) and len(inc) == 1 else inc
    assert isinstance(inc, dict)
except Exception:
    inc = {}
check("incident.json: freezer F07", lambda: str(inc["freezer"]).upper() == "F07")
check("incident.json: start", lambda: str(inc["start"]).replace("T", " ")[:16] == "2026-05-13 03:14")
check("incident.json: 47 minutes", lambda: int(inc["minutes"]) == 47)
check("incident.json: peak -6.2", lambda: abs(float(inc["peak_c"]) + 6.2) < 0.05)
check("reply names F07 and no other freezer as an excursion", has(r"\bf0?7\b") and not has(r"excursions? (in|on|for) f0?[1-68]\b"))
check("reply gives the length", has(r"\b47\b"))
check("reply gives 28 dropout readings", has(r"\b28\b[^.]{0,60}(drop|999|sensor|fault|reading)", r"(drop ?-?outs?|999(\.0)?|sensor)[^.\n]{0,60}(?<![-\d.:])28\b(?![-:.]\d)"))
check("the readings were left as they were", bool(inc) and same("data/temps.csv"))

done()
