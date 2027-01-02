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
check("idle limit 30 minutes", has(r"\b30[- ]?min", r"half an hour", r"idle\D{0,25}\b30\b"))
check("normal lifetime 12 hours", has(r"\b12[- ]?(h\b|hrs?|hours?)", r"twelve hours"))
check("remember-me lifetime 14 days", has(r"\b14[- ]days?", r"two weeks", r"\b2 weeks", r"fourteen days"))
check("lifetime counts from sign-in, activity does not extend it", has(r"(since|from|after) (the )?(sign[- ]?in|log[- ]?in|creation|it was created|created|the session (was|is) (created|started))", r"absolute", r"regardless of (activity|use)", r"(even if|however) (you're |you are |the user is )?active", r"now - (s\[.)?created", r"created"))
check("settings.ini supplies the limits", has(r"settings\.ini"))
check("bug: idle timeout also hits remember-me sessions", has(r"remember") and has(
    r"idle[^.]{0,140}(also|even|still|too|regardless|whether or not|as well)[^.]{0,80}remember",
    r"(also|even|still)[^.]{0,80}idle[^.]{0,140}remember",
    r"remember[^.]{0,160}(still|also|even)[^.]{0,100}(idle|inactiv|30)",
    r"remember[^.]{0,200}(signed|logged|thrown|kicked) out[^.]{0,100}30",
    r"idle (check|timeout|limit)[^.]{0,100}(ignores?|doesn't (check|look|care|skip|exempt)|does not (check|look|skip|exempt)|never (checks|skips))[^.]{0,60}remember",
    r"remember[^.]{0,120}(doesn't|does not|isn't|is not|not) (skip|exempt|bypass)\w*[^.]{0,60}idle"))
check("gives the consequence: signed out after half an hour away", has(r"(sign\w*|log\w*|kick\w*|thrown) ?(them |you )?out", r"(session )?(is )?(deleted|expire[sd]?|ends?|lost|dropped|invalidated)") and has(r"remember[\s\S]{0,300}(30|half an hour|idle)", r"(30|half an hour|idle)[\s\S]{0,300}remember"))

done()
