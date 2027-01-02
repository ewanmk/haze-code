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


def entry(project, start, end, note=""):
    return {"project": project, "start": start, "end": end, "note": note}


DATA = [entry("acme", "2026-03-09 14:00", "2026-03-09 15:10", "bugfix"),
        entry("acme", "2026-03-02 09:00", "2026-03-02 09:05", "call"),
        entry("acme", "2026-02-27 09:00", "2026-02-27 17:00", "february"),
        entry("beta", "2026-03-03 10:00", "2026-03-03 12:00", "design"),
        entry("acme", "2026-03-31 23:30", "2026-04-01 00:30", "late")]


class Box:
    def __init__(self, data=DATA, ini="[punch]\nround_minutes = 15\ncurrency = EUR\n"):
        self.dir = Path(tempfile.mkdtemp())
        self.file = self.dir / "punch.json"
        self.file.write_text(json.dumps(data), encoding="utf-8")
        if ini:
            (self.dir / "punch.ini").write_text(ini, encoding="utf-8")

    def run(self, *args):
        env = {**os.environ, "PYTHONPATH": str(ROOT), "PUNCH_FILE": str(self.file), "PYTHONIOENCODING": "utf-8",
               "PYTHONDONTWRITEBYTECODE": "1"}
        try:
            return subprocess.run([sys.executable, "-m", "punch", *args], cwd=self.dir, env=env, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=1 if slow else 5)
        except subprocess.TimeoutExpired:
            slow.append(1)
            raise

    def ok(self, *args):
        r = self.run(*args)
        assert r.returncode == 0, r.stderr[-400:]
        return r.stdout


def invoice(rate="80", box=None, month="2026-03"):
    b = box or Box()
    b.ok("rate", "acme", rate)
    out = b.ok("invoice", "acme", "--month", month)
    rows = [l for l in out.splitlines() if re.search(r"bugfix|\bcall\b|\blate\b|february|design", l)]
    total = [l for l in out.splitlines() if l.strip().startswith("TOTAL")]
    assert len(total) == 1, "no single TOTAL line"
    return rows, total[0], out


def has(line, value):
    return re.search(rf"(?<![\d.:]){re.escape(value)}(?![\d:]|\.\d)", line.replace(",", "")) is not None


def t_lines_sorted():
    rows, _, _ = invoice()
    return len(rows) == 3 and "call" in rows[0] and "bugfix" in rows[1] and "late" in rows[2]


def t_line_contents():
    rows, _, _ = invoice()
    return all("2026-03-02" in l for l in rows[:1]) and "2026-03-31" in rows[2] and has(rows[2], "1:00") and has(rows[2], "80.00")


def t_rounding():
    rows, total, _ = invoice()
    return has(rows[0], "0:15") and has(rows[0], "20.00") and has(rows[1], "1:15") and has(rows[1], "100.00") and has(total, "2:30")


def t_total():
    _, total, _ = invoice()
    return has(total, "200.00")


def t_cents():
    data = [entry("acme", f"2026-03-0{d} 09:00", f"2026-03-0{d} 09:20", "call") for d in (1, 2, 3)]
    rows, total, _ = invoice("10", Box(data, ini=None))
    return all(has(r, "3.33") for r in rows) and has(total, "9.99")


def t_currency():
    rows, total, _ = invoice()
    return "EUR" in total


def t_default_currency():
    _, total, _ = invoice(box=Box(ini=None))
    return "USD" in total and has(total, "180.00")


def t_rate_persists():
    b = Box()
    b.ok("rate", "acme", "80")
    b.ok("rate", "acme", "72.50")
    return has(b.ok("invoice", "acme", "--month", "2026-02"), "580.00")


def t_bad_rate():
    b = Box()
    b.ok("rate", "acme", "80")
    for bad in ("0", "-5", "free", "nan"):
        r = b.run("rate", "acme", bad)
        assert r.returncode != 0 and "Traceback" not in r.stderr, bad
    return has(b.ok("invoice", "acme", "--month", "2026-02"), "640.00")


def t_no_rate():
    b = Box()
    b.ok("rate", "acme", "80")
    r = b.run("invoice", "beta", "--month", "2026-03")
    return r.returncode != 0 and "Traceback" not in r.stderr and r.stderr.strip() and "TOTAL" not in r.stdout


def t_running_timer():
    b = Box(DATA + [entry("acme", "2026-03-15 08:00", None, "open")])
    b.ok("rate", "acme", "80")
    r = b.run("invoice", "acme", "--month", "2026-03")
    total = next(l for l in r.stdout.splitlines() if l.strip().startswith("TOTAL"))
    return r.returncode == 0 and has(total, "200.00") and re.search(r"running|still|timer", r.stdout + r.stderr, re.I)


def t_report_amounts():
    b = Box()
    b.ok("rate", "acme", "80")
    lines = b.ok("report", "--month", "2026-03").splitlines()
    acme = next(l for l in lines if l.startswith("acme"))
    beta = next(l for l in lines if l.startswith("beta"))
    return has(acme, "200.00") and "EUR" in acme and has(acme, "2:30") and "EUR" not in beta and has(beta, "2:00")


def t_old_data_kept():
    b = Box()
    b.ok("rate", "acme", "80")
    b.ok("log", "beta", "2026-03-20 09:00", "2026-03-20 10:00")
    out = b.ok("report")
    return re.search(r"beta\s+3:00", out) and re.search(r"acme\s+10:30", out) and has(b.ok("invoice", "acme", "--month", "2026-02"), "640.00")


def t_old_data_timer():
    b = Box(DATA + [entry("beta", "2026-03-15 08:00", None)])
    b.ok("rate", "beta", "50")
    assert "beta" in b.ok("status")
    b.ok("stop")
    return b.ok("status").strip() == "idle" and re.search(r"acme\s+10:30", b.ok("report"))


def t_docs():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    return re.search(r"punch rate\b|`rate\b", readme) and re.search(r"punch invoice\b|`invoice\b", readme)


def t_project_tests():
    rows, _, _ = invoice()
    tmp = Path(tempfile.mkdtemp()) / "copy"
    shutil.copytree(ROOT, tmp, ignore=shutil.ignore_patterns("_check", "__pycache__", "punch.json", "punch.ini"))
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=tmp,
                       capture_output=True, text=True, timeout=15)
    assert r.returncode == 0, r.stdout[-600:]
    return (tmp / "tests" / "test_punch.py").is_file()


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
