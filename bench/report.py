"""Compare benchmark runs.   python report.py base other ...      (the first one is what the others are compared with)

"PC min" is how long the same work would take on the user's own PC: tokens read and written at the speeds measured there,
plus the time the tools took. It makes runs comparable that were made on different machines or with a different load.
"""
import json
import math
import os
import random
import sys
from collections import defaultdict
from pathlib import Path

RESULTS = Path(os.environ.get("BENCH_RESULTS", "/workspace/results"))
READ, WRITE = float(os.environ.get("PC_READ", 824)), float(os.environ.get("PC_WRITE", 51))      # tokens/s, Qwen4 35B on an RTX 5070


RETIRED = json.loads((Path(__file__).resolve().parent / "splits.json").read_text()).get("retired", {})


def load(name):
    runs = {}
    for line in (RESULTS / name / "runs.jsonl").read_text().splitlines():
        r = json.loads(line)
        runs[r["task"], r["n"]] = r                     # a repeated run replaces the older one
    return [r for r in runs.values() if not r.get("crashed") and r["task"] not in RETIRED]


def pc_secs(r):
    return (r.get("read") or 0) / READ + (r.get("wrote") or 0) / WRITE + min(r.get("tool_secs") or 0, 300)


def per_task(runs, f):
    d = defaultdict(list)
    for r in runs:
        d[r["task"]].append(f(r))
    return {k: sum(v) / len(v) for k, v in d.items()}


def boot(a: dict, b: dict, ratio=False, n=4000):
    """Difference b - a over the tasks both have (or ratio of sums), with a 90% interval from resampling the tasks."""
    keys = [k for k in a if k in b]
    if not keys:
        return 0, 0, 0
    def stat(ks):
        sa, sb = sum(a[k] for k in ks), sum(b[k] for k in ks)
        return sb / max(sa, 1e-9) if ratio else (sb - sa) / len(ks)
    rnd = random.Random(1)
    got = sorted(stat([rnd.choice(keys) for _ in keys]) for _ in range(n))
    return stat(keys), got[int(n * .05)], got[int(n * .95)]


def main():
    names = [n for n in sys.argv[1:] if not n.startswith("-")]
    data = {n: load(n) for n in names}
    suites = sorted({r["suite"] for rs in data.values() for r in rs})
    print(f"{'run':26} {'n':>4} {'score':>6} {'pass':>6} {'PC min':>7} {'steps':>6} {'wrote':>7} {'read':>7} {'bad calls':>9} {'late':>5}  " + " ".join(f"{s[:8]:>8}" for s in suites))
    for n, rs in data.items():
        ok = rs
        avg = lambda f: sum(f(r) for r in ok) / max(1, len(ok))      # noqa: E731
        by = " ".join(f"{sum(r['score'] for r in rs if r['suite'] == s) / max(1, sum(r['suite'] == s for r in rs)):8.3f}" for s in suites)
        print(f"{n:26} {len(rs):4} {sum(r['score'] for r in rs) / len(rs):6.3f} {sum(r['pass'] for r in rs) / len(rs):6.1%} {avg(pc_secs) / 60:7.2f} {avg(lambda r: r['steps']):6.1f} "
              f"{avg(lambda r: r['wrote']):7.0f} {avg(lambda r: r['read']):7.0f} {avg(lambda r: r['failed_calls']):9.2f} {sum(bool(r.get('late')) for r in rs):5}  {by}")
    base = data[names[0]]
    for n in names[1:]:
        s = boot(per_task(base, lambda r: r["score"]), per_task(data[n], lambda r: r["score"]))
        p = boot(per_task(base, lambda r: float(r["pass"])), per_task(data[n], lambda r: float(r["pass"])))
        t = boot(per_task(base, pc_secs), per_task(data[n], pc_secs), ratio=True)
        print(f"{n} vs {names[0]}: score {s[0]:+.3f} [{s[1]:+.3f}, {s[2]:+.3f}]  pass {p[0]:+.1%} [{p[1]:+.1%}, {p[2]:+.1%}]  time x{t[0]:.2f} [{t[1]:.2f}, {t[2]:.2f}]")
    if "-t" in sys.argv:
        tasks = sorted({r["task"] for rs in data.values() for r in rs})
        for t in tasks:
            row = []
            for n in names:
                rs = [r for r in data[n] if r["task"] == t]
                row.append(f"{sum(r['score'] for r in rs) / len(rs):5.2f} {sum(pc_secs(r) for r in rs) / len(rs) / 60:5.1f}m" if rs else " " * 12)
            print(f"{t:44} " + " | ".join(row))


if __name__ == "__main__":
    main()
