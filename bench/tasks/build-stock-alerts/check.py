import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path.cwd()
OLD = {"version": 1, "items": [{"sku": "GLUE", "name": "Wood glue", "quantity": 3, "location": "bench"}]}
slow = []


class Box:
    def __init__(self, data=None, settings=None):
        self.dir = Path(tempfile.mkdtemp())
        if data:
            (self.dir / "stock.json").write_text(json.dumps(data), encoding="utf-8")
        if settings:
            (self.dir / "stockroom.json").write_text(json.dumps(settings), encoding="utf-8")

    def run(self, *args):
        env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
        try:
            return subprocess.run([sys.executable, "-m", "stockroom", *args], cwd=self.dir, env=env, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=1 if slow else 5)
        except subprocess.TimeoutExpired:
            slow.append(1)
            raise

    def ok(self, *args):
        r = self.run(*args)
        assert r.returncode == 0, r.stderr[-400:]
        return r.stdout

    def row(self, sku, *args):
        rows = [l for l in self.ok(*(args or ["list"])).splitlines() if re.match(rf"\W*{sku}\b", l)]
        assert len(rows) == 1, f"no single row for {sku}"
        return rows[0]

    def is_low(self, sku):
        return re.search(r"\bLOW\b", self.row(sku)) is not None


made = []


def shelf(settings=None):
    b = Box(settings=settings)
    if made:
        (b.dir / "stock.json").write_bytes(made[0])
        return b
    b.ok("add", "AA", "Anchors", "5", "--reorder", "10")
    b.ok("add", "BB", "Bolts", "50", "--reorder", "10")
    b.ok("add", "CC", "Clips", "0")
    b.ok("add", "DD", "Dowels", "10", "--reorder", "10")
    b.ok("add", "EE", "Epoxy", "1", "--reorder", "2")
    made.append((b.dir / "stock.json").read_bytes())
    return b


def warned(r):
    return re.search(r"\blow\b", r.stdout + r.stderr, re.I) is not None


def t_marks():
    b = shelf()
    return [b.is_low(s) for s in ("AA", "BB", "CC", "DD", "EE")] == [True, False, False, True, True]


def t_low_command():
    out = shelf().ok("low")
    found = re.findall(r"^\W*(AA|BB|CC|DD|EE)\b", out, re.M)
    row = next(l for l in out.splitlines() if "Anchors" in l)
    return found == ["AA", "EE", "DD"] and re.search(r"\b5\b", row) and re.search(r"\b10\b", row)


def t_low_ties():
    b = Box()
    for sku in ("ZZ", "MM"):
        b.ok("add", sku, sku.lower(), "1", "--reorder", "3")
    return re.findall(r"^\W*(ZZ|MM)\b", b.ok("low"), re.M) == ["MM", "ZZ"]


def t_low_nothing():
    b = Box()
    b.ok("add", "BB", "Bolts", "50", "--reorder", "10")
    return b.ok("low").strip() == "Nothing to reorder."


def t_set_reorder():
    b = shelf()
    b.ok("set-reorder", "bb", "60")
    first = b.is_low("BB")
    b.ok("set-reorder", "BB", "0")
    return first and not b.is_low("BB")


def t_bad_level():
    b = shelf()
    for args in (("set-reorder", "AA", "-1"), ("set-reorder", "AA", "lots"), ("set-reorder", "NOPE", "1"),
                 ("add", "FF", "Felt", "1", "--reorder", "-2")):
        r = b.run(*args)
        assert r.returncode == 2 and "error:" in r.stderr, f"{args}: {r.returncode} {r.stderr[-200:]}"
    return b.is_low("AA") and "Felt" not in b.ok("list")


def t_warns_on_take():
    b = shelf()
    r = b.run("take", "BB", "40")
    assert r.returncode == 0 and "BB" in r.stdout
    return warned(r)


def t_no_false_warning():
    b = shelf()
    r = b.run("take", "BB", "5")
    c = b.run("set-reorder", "CC", "0")
    b.ok("add", "GG", "Gaskets", "5")
    n = b.run("take", "GG", "5")
    return c.returncode == 0 and r.returncode == 0 and n.returncode == 0 and not warned(r) and not warned(n)


def t_alerts_off():
    b = shelf({"alerts": False})
    r = b.run("take", "BB", "45")
    assert r.returncode == 0
    return not warned(r) and not any(b.is_low(s) for s in ("AA", "BB", "DD")) and "Anchors" in b.ok("low")


def t_old_data():
    b = Box(OLD)
    assert "Wood glue" in b.ok("list") and not b.is_low("GLUE")
    b.ok("set-reorder", "GLUE", "4")
    return b.is_low("GLUE")


def t_schema_bumped():
    b = Box(OLD)
    b.ok("restock", "GLUE", "1")
    data = json.loads((b.dir / "stock.json").read_text(encoding="utf-8"))
    src = (ROOT / "stockroom" / "store.py").read_text(encoding="utf-8")
    ns = subprocess.run([sys.executable, "-c", "from stockroom import store as s; print(s.SCHEMA_VERSION, 1 in s.MIGRATIONS)"],
                        cwd=ROOT, capture_output=True, text=True, timeout=5)
    return data["version"] == 2 and ns.stdout.split() == ["2", "True"] and "MIGRATIONS" in src


def t_csv_export():
    b = shelf()
    b.ok("export", "out.csv")
    with open(b.dir / "out.csv", newline="", encoding="utf-8-sig") as f:
        rows = {r["sku"]: r for r in csv.DictReader(f)}
    return rows["AA"]["reorder"] == "10" and rows["CC"]["reorder"] == "0"


def t_csv_import():
    b = Box()
    (b.dir / "new.csv").write_text("sku,name,quantity,location,reorder\nhh,Hinges,2,box,5\n", encoding="utf-8")
    b.ok("import", "new.csv")
    return b.is_low("HH")


def t_csv_import_old():
    b = Box()
    b.ok("add", "AA", "Anchors", "1", "--reorder", "3")
    (b.dir / "old.csv").write_text("sku,name,quantity,location\nii,Inserts,2,box\n", encoding="utf-8")
    b.ok("import", "old.csv")
    return "Inserts" in b.ok("list") and not b.is_low("II") and b.is_low("AA")


def t_help():
    b = Box()
    top = b.ok("--help")
    return re.search(r"^\s+low\b", top, re.M) and "set-reorder" in top and "--reorder" in b.ok("add", "--help")


def t_docs():
    log = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    unreleased = log.split("## Unreleased", 1)[1].split("\n## ", 1)[0]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    return re.search(r"reorder|low", unreleased, re.I) and "set-reorder" in readme and re.search(r"stockroom low\b|`low\b", readme)


def t_project_tests():
    assert shelf().is_low("AA"), "feature missing"
    tmp = Path(tempfile.mkdtemp()) / "copy"
    shutil.copytree(ROOT, tmp, ignore=shutil.ignore_patterns("_check", "__pycache__", "stock*.json"))
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=tmp,
                       capture_output=True, text=True, timeout=15)
    assert r.returncode == 0, r.stdout[-600:]
    return len(list((tmp / "tests").glob("test_*.py"))) >= 2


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
