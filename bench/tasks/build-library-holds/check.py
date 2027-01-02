import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path.cwd()
CLI = str(ROOT / "bin" / "shelf.js")
slow = []
OLD = {"books": [{"id": "b1", "title": "Dune", "author": ""}, {"id": "b2", "title": "Emma", "author": "Austen"}],
       "members": [{"id": "m1", "name": "Ana"}, {"id": "m2", "name": "Bo"}],
       "loans": [{"book": "b1", "member": "m1", "out": "2026-01-01", "due": "2026-01-22", "returned": None}],
       "nextBook": 3, "nextMember": 3}


class Box:
    def __init__(self, data=None, config=None):
        self.dir = Path(tempfile.mkdtemp())
        self.env = {**os.environ, "SHELF_DB": str(self.dir / "db.json"), "SHELF_TODAY": "2026-05-01"}
        if data:
            (self.dir / "db.json").write_text(json.dumps(data), encoding="utf-8")
        if config:
            (self.dir / "shelf.config.json").write_text(json.dumps(config), encoding="utf-8")

    def run(self, *args):
        try:
            return subprocess.run(["node", CLI, *args], cwd=self.dir, env=self.env, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=1 if slow else 5)
        except subprocess.TimeoutExpired:
            slow.append(1)
            raise

    def ok(self, *args):
        r = self.run(*args)
        assert r.returncode == 0, f"{args}: {r.stderr[-300:]}"
        return r.stdout

    def no(self, *args):
        r = self.run(*args)
        assert r.returncode == 1 and r.stderr.strip() and not re.search(r"^\s+at ", r.stderr, re.M), f"{args}: {r.returncode} {r.stderr[-300:]}"

    def line(self, book):
        return next(l for l in self.ok("list").splitlines() if l.startswith(f"{book} "))


def library(config=None):
    """Five books and four members; Ana has b1 out. Written in the format shelf already uses."""
    names = ["Dune", "Emma", "Ivanhoe", "Beloved", "Walden"]
    data = {"books": [{"id": f"b{i}", "title": t, "author": ""} for i, t in enumerate(names, 1)],
            "members": [{"id": f"m{i}", "name": n} for i, n in enumerate(["Ana", "Bo", "Cy", "Dee"], 1)],
            "loans": [{"book": "b1", "member": "m1", "out": "2026-05-01", "due": "2026-05-22", "returned": None}],
            "nextBook": 6, "nextMember": 5}
    return Box(data, config)


def queued(b, book="b1"):
    lines = b.ok("show", book).splitlines()[1:]
    return [n for l in lines for n in ("Ana", "Bo", "Cy", "Dee") if re.search(rf"\b{n}\b", l)]


def held(b, book, name):
    return f"held for {name}" in b.line(book) and f"held for {name}" in b.ok("show", book)


def t_queue_order():
    b = library()
    for m in ("m3", "m2", "m4"):
        b.ok("hold", "b1", m)
    return queued(b) == ["Cy", "Bo", "Dee"]


def t_unhold():
    b = library()
    for m in ("m2", "m3"):
        b.ok("hold", "b1", m)
    b.ok("unhold", "b1", "m2")
    b.no("unhold", "b1", "m2")
    return queued(b) == ["Cy"]


def t_refuses_available():
    b = library()
    b.ok("hold", "b1", "m2")
    b.no("hold", "b2", "m2")
    return True


def t_refuses_own_and_twice():
    b = library()
    b.no("hold", "b1", "m1")
    b.ok("hold", "b1", "m2")
    b.no("hold", "b1", "m2")
    return queued(b) == ["Bo"]


def t_refuses_unknown():
    b = library()
    b.ok("hold", "b1", "m2")
    b.no("hold", "b9", "m2")
    b.no("hold", "b1", "m9")
    return queued(b) == ["Bo"]


def t_max_holds():
    b = library()
    for book in ("b2", "b3", "b4"):
        b.ok("lend", book, "m1" if book != "b4" else "m3")
    b.ok("lend", "b5", "m3")
    for book in ("b1", "b2", "b3"):
        b.ok("hold", book, "m2")
    b.no("hold", "b4", "m2")
    return True


def t_max_holds_config():
    b = library({"maxHolds": 1})
    b.ok("lend", "b2", "m1")
    b.ok("hold", "b1", "m2")
    b.no("hold", "b2", "m2")
    return True


def returned(b):
    b.ok("hold", "b1", "m2")
    b.ok("hold", "b1", "m3")
    return b.ok("return", "b1")


def t_return_announces():
    out = returned(library())
    return "Bo" in out and "Cy" not in out


def t_shows_held():
    b = library()
    returned(b)
    return held(b, "b1", "Bo")


def t_not_available():
    b = library()
    returned(b)
    out = b.ok("list", "--available")
    return "Dune" not in out and "Emma" in out and "held for Bo" in b.line("b1")


def t_reserved():
    b = library()
    returned(b)
    b.no("lend", "b1", "m3")
    b.no("lend", "b1", "m4")
    return held(b, "b1", "Bo")


def t_holder_borrows():
    b = library()
    returned(b)
    b.ok("lend", "b1", "m2")
    assert "out to Bo" in b.line("b1") and queued(b) == ["Cy"]
    return "Cy" in b.ok("return", "b1") and held(b, "b1", "Cy")


def t_hold_on_reserved():
    b = library()
    returned(b)
    b.ok("hold", "b1", "m4")
    return queued(b) == ["Bo", "Cy", "Dee"]


def t_unhold_reserved():
    b = library()
    returned(b)
    b.ok("unhold", "b1", "m2")
    assert held(b, "b1", "Cy")
    b.ok("unhold", "b1", "m3")
    return "available" in b.line("b1")


def t_member_removed():
    b = library()
    returned(b)
    b.ok("member", "remove", "m2")
    return held(b, "b1", "Cy") and queued(b) == ["Cy"]


def t_old_data():
    b = Box(OLD)
    assert "out to Ana" in b.line("b1")
    b.ok("hold", "b1", "m2")
    assert "Bo" in b.ok("return", "b1")
    return "held for Bo" in b.line("b1") and "Austen" in b.line("b2")


def t_old_data_member_remove():
    b = Box(OLD)
    b.ok("member", "remove", "m2")
    assert "Bo" not in json.dumps(json.loads((b.dir / "db.json").read_text(encoding="utf-8"))["members"])
    b.ok("return", "b1")
    return "available" in b.line("b1") and (ROOT / "src").is_dir() and "unhold" in b.ok("help")


def t_docs():
    text = Box().ok("help")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    return all(re.search(r"(?<![\w-])hold\b", s) and "unhold" in s for s in (text, readme))


def t_project_tests():
    b = library()
    b.ok("hold", "b1", "m2")
    tmp = Path(tempfile.mkdtemp()) / "copy"
    shutil.copytree(ROOT, tmp, ignore=shutil.ignore_patterns("_check", "library.json", "shelf.config.json"))
    files = [str(p.relative_to(tmp)) for p in tmp.rglob("*.test.js")]
    env = {k: v for k, v in os.environ.items() if not k.startswith("SHELF_")}
    r = subprocess.run(["node", "--test", *files], cwd=tmp, env=env, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=15)
    assert r.returncode == 0, r.stdout[-600:]
    return len(files) >= 2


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
