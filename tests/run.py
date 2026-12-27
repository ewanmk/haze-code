"""Runs every group of tests at the same time, each in its own process.  python tests/run.py"""
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

here = Path(__file__).parent
groups = re.findall(r"^class (\w+)\((?:Base|unittest\.TestCase)\)", (here / "test_haze.py").read_text(encoding="utf-8"), re.M)
groups.remove("Base")


def run(group):
    return subprocess.run([sys.executable, "-m", "unittest", f"tests.test_haze.{group}"], cwd=here.parent, capture_output=True, text=True)


with ThreadPoolExecutor(6) as pool:
    results = list(pool.map(run, groups))
total = 0
for group, r in zip(groups, results):
    total += int((re.search(r"Ran (\d+)", r.stderr) or [0, 0])[1])
    if r.returncode:
        print(f"--- {group}\n{r.stderr}")
print(f"{total} tests,", "all passed" if not any(r.returncode for r in results) else "SOME FAILED")
sys.exit(any(r.returncode for r in results))
