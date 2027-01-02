import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path.cwd()
slow = []
MEMBERS = ["Ana", "Bo", "Cy", "Dee"]
TASKS = ["bins", "floor", "kitchen"]
# ISO week 10 starts on Monday 2026-03-02: bins Cy, floor Dee, kitchen Ana
WEEK = "2026-03-02"


class Box:
    def __init__(self, members=MEMBERS, tasks=TASKS):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "chores.json").write_text(json.dumps({"members": members, "tasks": tasks}), encoding="utf-8")

    def run(self, *args):
        env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
        try:
            return subprocess.run([sys.executable, "-m", "chores", *args], cwd=self.dir, env=env, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=1 if slow else 5)
        except subprocess.TimeoutExpired:
            slow.append(1)
            raise

    def ok(self, *args):
        r = self.run(*args)
        assert r.returncode == 0, f"{args}: {r.stderr[-300:]}"
        return r.stdout

    def week(self, day=WEEK):
        out = self.ok("show", "--from", day, "--weeks", "1")
        return dict(re.findall(r"^\s+(\w+): (\w+)\s*$", out, re.M))

    def who(self, day=WEEK):
        return [self.week(day).get(t) for t in TASKS]


def away(*entries, box=None):
    b = box or Box()
    for e in entries:
        b.ok("away", *e)
    return b


def t_next_person():
    return away(("Cy", "2026-03-02", "2026-03-08")).who() == ["Dee", "Dee", "Ana"]


def t_wraps_and_skips():
    b = away(("Dee", WEEK, WEEK), ("Ana", WEEK, WEEK))
    return b.who() == ["Cy", "Bo", "Bo"]


def t_other_weeks_unchanged():
    b = away(("Cy", "2026-03-09", "2026-03-15"))
    return b.who() == ["Cy", "Dee", "Ana"] and "Cy" not in b.who("2026-03-09") and b.who("2026-03-16") == ["Ana", "Bo", "Cy"]


def t_partial_start():
    return away(("Cy", "2026-02-20", "2026-03-02")).who() == ["Dee", "Dee", "Ana"]


def t_partial_end():
    return away(("Cy", "2026-03-08", "2026-03-20")).who() == ["Dee", "Dee", "Ana"]


def t_just_outside():
    b = away(("Cy", "2026-02-25", "2026-03-01"), ("Cy", "2026-03-09", "2026-03-09"))
    return b.who() == ["Cy", "Dee", "Ana"] and "Cy" not in b.who("2026-03-11")


def t_nobody():
    b = away(*[(n, WEEK, WEEK) for n in MEMBERS])
    return b.who() == ["nobody"] * 3


def t_name_case():
    return away(("cY", WEEK, WEEK)).who() == ["Dee", "Dee", "Ana"]


def t_stats():
    b = away(("Cy", WEEK, WEEK))
    got = dict(re.findall(r"^(\w+): (\d+)", b.ok("stats", "--from", WEEK, "--weeks", "1"), re.M))
    return {k: int(v) for k, v in got.items() if k in MEMBERS} == {"Ana": 1, "Bo": 0, "Cy": 0, "Dee": 2}


def t_ics():
    b = away(("Cy", WEEK, WEEK))
    b.ok("ics", "out.ics", "--from", WEEK, "--weeks", "1")
    text = (b.dir / "out.ics").read_text(encoding="utf-8")
    return "bins (Dee)" in text and "(Cy)" not in text


def t_list():
    b = away(("Dee", "2026-05-01", "2026-05-09"), ("bo", "2026-04-02", "2026-04-03"))
    lines = [l for l in b.ok("away").splitlines() if re.search(r"\d{4}-\d\d-\d\d", l)]
    return (len(lines) == 2 and all(x in lines[0] for x in ("Bo", "2026-04-02", "2026-04-03"))
            and all(x in lines[1] for x in ("Dee", "2026-05-01", "2026-05-09")))


def t_rejects():
    b = away(("Cy", WEEK, WEEK))
    for args in (("Zed", WEEK, WEEK), ("Dee", "soon", WEEK), ("Dee", WEEK, "2026-02-30"), ("Dee", "2026-03-08", "2026-03-02")):
        r = b.run("away", *args)
        assert r.returncode != 0 and r.stderr.strip() and "Traceback" not in r.stderr, args
    return b.who() == ["Dee", "Dee", "Ana"]


def t_remove_member():
    b = away(("Bo", "2026-04-06", "2026-04-07"), ("Dee", "2026-05-01", "2026-05-02"))
    b.ok("member", "remove", "bo")
    listing = b.ok("away")
    assert "Bo" not in listing and "Dee" in listing
    b.ok("member", "add", "Bo")
    return "2026-04-06" not in b.ok("away")


def t_old_data():
    b = Box()
    plain = b.who() == ["Cy", "Dee", "Ana"]
    b.ok("away")
    b.ok("member", "remove", "Dee")
    b.ok("away", "Ana", WEEK, WEEK)
    return plain and "Ana" not in b.who()


def t_docs():
    b = Box()
    return re.search(r"^\s+away\b", b.ok("--help"), re.M) and re.search(r"chores away\b|`away\b", (ROOT / "README.md").read_text(encoding="utf-8"))


def t_project_tests():
    assert away(("Cy", WEEK, WEEK)).who()[0] == "Dee", "feature missing"
    tmp = Path(tempfile.mkdtemp()) / "copy"
    shutil.copytree(ROOT, tmp, ignore=shutil.ignore_patterns("_check", "__pycache__", "chores.json"))
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=tmp,
                       capture_output=True, text=True, timeout=15)
    assert r.returncode == 0, r.stdout[-600:]
    return (tmp / "tests" / "test_rota.py").is_file()


tests = [v for k, v in list(globals().items()) if k.startswith("t_")]
points = 0
for t in tests:
    try:
        assert t(), "wrong result"
        points += 1
        print("PASS", t.__name__)
    except Exception as e:
        print("FAIL", t.__name__, str(e)[:300])
print(f"SCORE {points}/{len(tests)}")
