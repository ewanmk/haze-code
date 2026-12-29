"""Runs every group of tests at the same time, each in its own process.  python tests/run.py"""
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

here = Path(__file__).parent
parts = re.split(r"^class (\w+)", (here / "test_haze.py").read_text(encoding="utf-8"), flags=re.M)
tests = {name: len(re.findall(r"^    def test_", body, re.M)) for name, body in zip(parts[1::2], parts[2::2])}
groups = [g for g, n in tests.items() if n]
SLOW = ["Claude", "Jobs", "NewTools", "FinishHooks", "CommandHooks", "EditHooks", "Agent"]          # these first, so none is left running alone at the end
groups.sort(key=lambda g: SLOW.index(g) if g in SLOW else len(SLOW))


def run(group):
    start = time.time()
    r = subprocess.run([sys.executable, "-m", "unittest", f"tests.test_haze.{group}"], cwd=here.parent, capture_output=True, text=True)
    took[group] = time.time() - start
    return r


took = {}
with ThreadPoolExecutor(8) as pool:
    results = list(pool.map(run, groups))
total = 0
for group, r in zip(groups, results):
    total += int((re.search(r"Ran (\d+)", r.stderr) or [0, 0])[1])
    if r.returncode:
        print(f"--- {group}\n{r.stderr}")
failed = any(r.returncode for r in results) or total != sum(tests.values())
print(f"{total} of {sum(tests.values())} tests ran,", "SOME FAILED" if failed else "all passed")
if "-t" in sys.argv:
    print(", ".join(f"{g} {s:.0f}s" for g, s in sorted(took.items(), key=lambda x: -x[1])))
sys.exit(failed)
