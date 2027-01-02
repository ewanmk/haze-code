import os
import subprocess
import sys
import time
from pathlib import Path

START = time.monotonic()
ORIGINAL = Path(os.environ.get("ORIGINAL", "."))


def execute(command, cwd=".", timeout=8):
    """Output of a probe, or None if it failed, hung or we are out of time."""
    left = 27 - (time.monotonic() - START)
    if left <= 0.2:
        return None
    try:
        r = subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=min(timeout, left))
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def python(body, cwd=".", timeout=8):
    return execute([sys.executable, "-B", "-c", PRELUDE + body + "\nprint('__ok__')"], cwd, timeout)


def node(body, cwd=".", timeout=8):
    return execute(["node", "-e", PRELUDE + body + "\n;console.log('__ok__')"], cwd, timeout)


def passed(output):
    return output is not None and output.rstrip().endswith("__ok__")


def finish(results):
    for name, ok in results:
        print(("pass " if ok else "FAIL ") + name)
    print(f"SCORE {sum(bool(ok) for _, ok in results)}/{len(results)}")

PRELUDE = '\nimport os, subprocess, sys, tempfile\nfrom datetime import date, timedelta\nfrom pathlib import Path\n\nfor f in (Path(os.environ["ORIGINAL"]) / "vendor/tinytable").glob("*.*"):\n    mine = Path("vendor/tinytable") / f.name\n    assert mine.read_bytes().replace(b"\\r\\n", b"\\n") == f.read_bytes().replace(b"\\r\\n", b"\\n"), f"vendored file changed: {f.name}"\n\nfrom library import books, holds, loans, members, notices, search, stats\nfrom library.db import open_database\nfrom library.errors import LibraryError\n\nT = date(2026, 3, 3)\nD = timedelta\ndb = open_database()\nISBN = ["9780306406157", "9781861972712", "9780131103627", "9780201633610", "9780262033848"]\ndef book(n=0, title=None, copies=1): return books.add_book(db, ISBN[n], title or f"Book {n}", "A. Writer", copies)\ndef member(name, tier="standard"): return members.add_member(db, name, f"{name}@x.org", tier)\ndef refuses(f, *a):\n    try:\n        f(*a)\n    except LibraryError:\n        return\n    raise AssertionError("should have been refused")\n\npath = os.path.join(tempfile.mkdtemp(), "lib.json")\ndef run(*argv, code=0):\n    r = subprocess.run([sys.executable, "-B", "-m", "library.cli", "--db", path, "--today", "2026-03-03", *argv],\n                       capture_output=True, text=True, timeout=6)\n    assert r.returncode == code, r.stdout + r.stderr\n    return r.stdout + r.stderr\n'

CASES = [('adding a known ISBN adds copies', 'a = book(); assert a == 1 and book(copies=2) == a and books.get_book(db, a)["copies"] == 3 and book(1) == 2'), ('members, duplicate e-mail refused', 'assert member("ann") == 1 and member("bo") == 2; refuses(member, "ann")'), ('loan limit', '\nm = member("ann", "junior"); ids = [book(n) for n in range(3)]\nloans.lend(db, ids[0], m, T); loans.lend(db, ids[1], m, T); refuses(loans.lend, db, ids[2], m, T)'), ('no copy left means no loan', '\nb, a, c = book(), member("ann"), member("cy")\nassert loans.lend(db, b, a, T) == 1; refuses(loans.lend, db, b, c, T)'), ('late return is fined', '\nb, a = book(), member("ann"); l = loans.lend(db, b, a, T)\nassert loans.give_back(db, l, date(2026, 3, 27)) == 75 and members.get_member(db, a)["owes"] == 75\nassert members.pay(db, a, 50) == 25; refuses(loans.give_back, db, l, T)'), ('renewal and holds block each other', '\nb, a, c = book(), member("ann"), member("cy"); l = loans.lend(db, b, a, T)\nassert loans.renew(db, l, T + D(7)) == "2026-03-31"\nh = holds.place_hold(db, b, c, T); assert h == 1\nrefuses(loans.renew, db, l, T); refuses(holds.place_hold, db, b, c, T)'), ('returned book is set aside, then collected', '\nb, a, c = book(), member("ann"), member("cy"); l = loans.lend(db, b, a, T)\nholds.place_hold(db, b, c, T); loans.give_back(db, l, T)\nassert notices.pickup_notices(db) == ["cy@x.org: \'Book 0\' is waiting for you until 2026-03-10."]\nrefuses(loans.lend, db, b, a, T); loans.lend(db, b, c, T); assert notices.pickup_notices(db) == []'), ('uncollected hold passes to the next', '\nb, a, c, d = book(), member("ann"), member("cy"), member("di"); l = loans.lend(db, b, a, T)\nholds.place_hold(db, b, c, T); holds.place_hold(db, b, d, T); loans.give_back(db, l, T)\nassert holds.expire(db, T + D(8)) == 1\nassert [n.split(":")[0] for n in notices.pickup_notices(db)] == ["di@x.org"]'), ('search', '\nbook(0, "The Garden"); book(1, "Garden Paths"); book(2, "Rivers")\nassert [x["title"] for x in search.search(db, "garden")] == ["Garden Paths", "The Garden"]'), ('overdue list, longest first', '\na = member("ann"); loans.lend(db, book(0), a, T + D(7)); loans.lend(db, book(1), a, T)\nassert [(r["title"], r["member"]) for r in notices.overdue(db, date(2026, 5, 2))] == [("Book 1", "ann"), ("Book 0", "ann")]'), ('history with a withdrawn book', '\na = member("ann"); x, y, z = book(0), book(1), book(2)\nfor i, b in enumerate((x, y, z)):\n    loans.give_back(db, loans.lend(db, b, a, T + D(i)), T + D(i))\nassert books.remove_copy(db, y) == 0\nassert [r[1] for r in notices.history(db, a, limit=2)] == ["Book 2", "(withdrawn)"]'), ('statistics', '\na, x, y = member("ann"), book(0, copies=3), book(1)\nloans.give_back(db, loans.lend(db, x, a, T), T); loans.lend(db, x, a, T); loans.lend(db, y, a, T)\nassert stats.popular(db, 2026) == [("Book 0", 2), ("Book 1", 1)]\nassert stats.totals(db) == {"books": 2, "copies": 4, "members": 1, "on_loan": 2, "owed": 0}\nbooks.remove_copy(db, x); assert stats.totals(db)["copies"] == 3'), ('unknown ids are reported properly', '\nrefuses(books.get_book, db, 9); refuses(members.get_member, db, 9); refuses(loans.give_back, db, 9, T)\nassert "error" in run("lend", "7", "7", code=1)'), ('changes survive between commands', '\nrun("add-book", ISBN[0], "Dune", "Herbert"); run("add-member", "Ann", "a@x.org"); run("add-member", "Bo", "b@x.org")\nrun("lend", "1", "1"); assert "error" in run("lend", "1", "2", code=1)\nrun("hold", "1", "2"); assert "returned" in run("return", "1"); assert "b@x.org" in run("notices")\nrun("cancel-hold", "1"); assert run("notices").strip() == ""')]
finish([(name, passed(python(code))) for name, code in CASES])
