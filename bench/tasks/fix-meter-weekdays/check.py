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

PRELUDE = '\nimport csv, tempfile, json\nfrom datetime import date\nfrom pathlib import Path\nfrom meterbill import ingest, invoicing\nfrom meterbill.config import load_config\nfrom meterbill.reports import weekly, monthly\nfrom meterbill.storage import Store\n\nPEOPLE = [{"id": i, "name": i, "utc_offset": o} for i, o in\n          (("NY", "-05:00"), ("TK", "+09:00"), ("IN", "+05:30"), ("UK", "+00:00"))]\n\ndef load(*rows):\n    root = Path(tempfile.mkdtemp())\n    (root / "customers.json").write_text(json.dumps(PEOPLE))\n    store = Store(root)\n    with open(root / "u.csv", "w", newline="") as f:\n        w = csv.writer(f)\n        w.writerow(["event_id", "customer_id", "kind", "quantity", "timestamp"])\n        for n, (who, stamp) in enumerate(rows):\n            w.writerow([f"E{n}", who, "day_pass", 1, stamp])\n    added, problems = ingest.import_file(store, root / "u.csv")\n    return store, added, problems\n\ndef days(who, stamp):\n    store, added, problems = load((who, stamp))\n    assert added == 1, problems\n    out = []\n    for monday in (date(2026, 2, 23), date(2026, 3, 2), date(2026, 3, 9)):\n        out += [r["day"] for r in weekly.weekly_rows(store, load_config(store.root), who, monday) if r["day_pass"]]\n    return out\n\ndef on(who, stamp, d):\n    got = days(who, stamp)\n    assert got == [date(2026, 3, d)], (stamp, got)\n'

CASES = [('UTC stamp, member west of UTC', 'on("NY", "2026-03-04T02:00:00Z", 3)'), ('UTC stamp, member east of UTC', 'on("TK", "2026-03-03T20:00:00Z", 4)'), ('UTC stamp, half hour offset', 'on("IN", "2026-03-03T18:45:00Z", 4); on("IN", "2026-03-03T18:15:00Z", 3)'), ('explicit negative offset', 'on("NY", "2026-03-04T01:30:00-05:00", 4)'), ('explicit positive offset', 'on("TK", "2026-03-03T23:00:00+09:00", 3)'), ('offset with fraction', 'on("NY", "2026-03-04T02:15:00.250-05:00", 4)'), ('plain local time, west', 'on("NY", "2026-03-04 02:00:00", 4)'), ('plain local time, east', 'on("TK", "2026-03-03 23:10:00", 3)'), ('stamp from another zone', 'on("NY", "2026-03-04T05:30:00+01:00", 3)'), ('stored value is true UTC', '\nstore, _, _ = load(("NY", "2026-03-04T01:30:00-05:00"), ("TK", "2026-03-04 09:00:00"))\ngot = [e.at.strftime("%d %H:%M") for e in sorted(store.events(), key=lambda e: e.id)]\nassert got == ["04 06:30", "04 00:00"], got\n'), ('invoice month boundary', '\nstore, _, _ = load(("TK", "2026-03-31 23:30:00"), ("TK", "2026-03-01T01:00:00+09:00"))\ninv = invoicing.create_invoice(store, load_config(store.root), "TK", "2026-03")\nassert [l["quantity"] for l in inv.lines if l["label"] == "Day passes"] == [2], inv.lines\n'), ('monthly overview', '\nstore, _, _ = load(("NY", "2026-03-31 22:00:00"), ("NY", "2026-03-01T00:30:00-05:00"))\nrow = [r for r in monthly.monthly_rows(store, "2026-03") if r["customer"] == "NY"][0]\nassert row["day_pass"] == 2, row\n'), ('import still skips repeats and reports bad rows', '\nstore, added, problems = load(("NY", "2026-03-04T12:00:00Z"), ("XX", "2026-03-04T12:00:00Z"), ("NY", "yesterday"))\nassert added == 1 and len(problems) == 2, (added, problems)\nassert ingest.import_file(store, store.root / "u.csv")[0] == 0\n')]
finish([(name, passed(python(code))) for name, code in CASES])
