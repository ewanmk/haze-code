import csv
import datetime
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path("spend.py").resolve()
slow = []


class Box:
    """A fresh folder with its own data file."""

    def __init__(self, env_file=True):
        self.dir = Path(tempfile.mkdtemp())
        self.env = {k: v for k, v in os.environ.items() if k != "SPEND_FILE"}
        self.env["PYTHONIOENCODING"] = "utf-8"
        self.data = self.dir / "spend.json"
        if env_file:
            (self.dir / "elsewhere").mkdir()
            self.data = self.dir / "elsewhere" / "mine.json"
            self.env["SPEND_FILE"] = str(self.data)

    def run(self, *args):
        try:
            return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.dir, env=self.env, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=1 if slow else 5)
        except subprocess.TimeoutExpired:
            slow.append(1)
            raise

    def ok(self, *args):
        r = self.run(*args)
        assert r.returncode == 0, r.stderr
        return r.stdout

    def add(self, amount, cat, date="2026-03-10", note=None):
        out = self.ok("add", amount, cat, "--date", date, *(["--note", note] if note else []))
        return int(out.strip())

    def lines(self, *args):
        return [l for l in self.ok(*args).splitlines() if l.strip()]

    def refuses(self, *args):
        before = self.data.read_bytes() if self.data.exists() else None
        r = self.run(*args)
        assert r.returncode != 0, f"{args} was accepted"
        assert r.stderr.strip() and "Traceback" not in r.stderr, r.stderr
        assert (self.data.read_bytes() if self.data.exists() else None) == before, "file changed"


def filled():
    b = Box()
    ids = [b.add("12.5", "Food", "2026-03-10", "lunch"), b.add("40", "travel", "2026-02-01", "bus"),
           b.add("3.25", "food", "2026-03-02", "coffee")]
    return b, ids


def t_add_ids():
    _, ids = filled()
    return len(set(ids)) == 3 and SCRIPT.exists()


def t_list_sorted():
    b, ids = filled()
    lines = b.lines("list")
    assert len(lines) == 3
    for line, (i, date, cat, amt, note) in zip(lines, [(ids[1], "2026-02-01", "travel", "40.00", "bus"),
                                                      (ids[2], "2026-03-02", "food", "3.25", "coffee"),
                                                      (ids[0], "2026-03-10", "food", "12.50", "lunch")]):
        assert all(x in line for x in (date, cat, amt, note)) and re.search(rf"(?<![\d.-]){i}(?![\d.-])", line), line
    return True


def t_list_month():
    b, _ = filled()
    lines = b.lines("list", "--month", "2026-03")
    return len(lines) == 2 and all("2026-03" in l for l in lines)


def t_list_category():
    b, _ = filled()
    lines = b.lines("list", "--category", "FOOD")
    return len(lines) == 2 and all("food" in l for l in lines)


def summary(b, *args):
    return [re.sub(r"\s+", " ", l.strip()) for l in b.lines("summary", *args)]


def t_summary():
    b, _ = filled()
    return summary(b) == ["travel: 40.00", "food: 15.75", "total: 55.75"]


def t_summary_month():
    b, _ = filled()
    return summary(b, "--month", "2026-03") == ["food: 15.75", "total: 15.75"]


def t_exact():
    b = Box()
    for amount in ("0.1", "0.2", "1.15", "2.30"):
        b.add(amount, "x")
    return summary(b) == ["x: 3.75", "total: 3.75"]


def t_remove():
    b, ids = filled()
    b.ok("remove", str(ids[0]))
    return len(b.lines("list")) == 2 and "lunch" not in b.ok("list")


def t_no_reuse():
    b, ids = filled()
    b.ok("remove", str(ids[2]))
    return b.add("1", "food") not in ids


def t_bad_amount():
    b, _ = filled()
    for bad in ("-5", "0", "abc", "1.234", "nan", "inf"):
        b.refuses("add", bad, "food")
    return True


def t_bad_date():
    b, _ = filled()
    for bad in ("2026-02-30", "2026-13-01", "yesterday"):
        b.refuses("add", "5", "food", "--date", bad)
    return True


def t_bad_id():
    b, _ = filled()
    b.refuses("remove", "999")
    return True


def t_today():
    b = Box()
    before = datetime.date.today().isoformat()
    b.ok("add", "5", "food")
    out = b.ok("list")
    return before in out or datetime.date.today().isoformat() in out


def t_empty():
    b = Box()
    return b.ok("list").strip() == "" and summary(b) == ["total: 0.00"]


def t_corrupt():
    for args in (("list",), ("add", "5", "food")):
        b = Box()
        b.data.write_text('{"items": [ broken', encoding="utf-8")
        b.refuses(*args)
    return True


def t_export():
    b = Box()
    note = 'tea, "the good one"'
    i = b.add("7", "Food", "2026-03-10", note)
    b.ok("export", "out.csv")
    with open(b.dir / "out.csv", newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    return rows == [["id", "date", "category", "amount", "note"], [str(i), "2026-03-10", "food", "7.00", note]]


def t_location():
    b = Box()
    b.add("5", "food")
    d = Box(env_file=False)
    d.add("5", "food")
    return b.data.is_file() and not (b.dir / "spend.json").exists() and d.data.is_file()


tests = [v for k, v in list(globals().items()) if k.startswith("t_")]
points = 0
for t in tests:
    try:
        assert SCRIPT.is_file(), "no spend.py"
        assert t(), "wrong result"
        points += 1
        print("PASS", t.__name__)
    except Exception as e:
        print("FAIL", t.__name__, str(e)[:200])
print(f"SCORE {points}/{len(tests)}")
