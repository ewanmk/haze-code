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

PRELUDE = "\nconst assert = require('assert/strict');\nconst path = require('path');\nconst Module = require('module');\nconst load = (p) => require(path.resolve(p));\nconst real = Module._load;\nconst found = new Map();\nModule._load = function (request, ...rest) {\n  if (request === 'node:test' || request === 'test') return (name, fn) => found.set(name, fn);\n  return real.call(this, request, ...rest);\n};\nfunction one(file, name) {\n  load(`_check/${file}.test.js`);\n  assert.ok(found.has(name), name);\n  found.get(name)();\n}\n"

CASES = [('discounts: a coupon works on its last day', "{one('discounts', 'a coupon works on its last day');}"), ('discounts: a coupon fails after its last day', "{one('discounts', 'a coupon fails after its last day');}"), ('discounts: a coupon stops at its limit', "{one('discounts', 'a coupon stops at its limit');}"), ('discounts: group discount and coupon are not added up', "{one('discounts', 'group discount and coupon are not added up');}"), ('holds: a hold blocks others for ten minutes', "{one('holds', 'a hold blocks others for ten minutes');}"), ('holds: a hold is gone after exactly ten minutes', "{one('holds', 'a hold is gone after exactly ten minutes');}"), ('holds: your own hold does not block you', "{one('holds', 'your own hold does not block you');}"), ('reports: csv quotes awkward names', "{one('reports', 'csv quotes awkward names');}"), ('reports: daily sales add up', "{one('reports', 'daily sales add up');}"), ('seats: rows continue after Z', "{one('seats', 'rows continue after Z');}"), ('seats: best available does not span an aisle', "{one('seats', 'best available does not span an aisle');}"), ('waitlist: returned seats go to the first who fits', "{one('waitlist', 'returned seats go to the first who fits');}"), ('row names and indexes agree far back', "{\nconst { rowName, rowIndex } = load('src/seats');\nfor (let i = 0; i < 900; i += 1) assert.equal(rowIndex(rowName(i)), i, rowName(i));\nassert.equal(rowName(52), 'BA'); assert.equal(rowName(702), 'AAA');}"), ('waiting list serves several in order', "{\nconst waitlist = load('src/waitlist');\nconst { buy } = load('src/orders');\nconst { refund } = load('src/refunds');\nconst { theatre, NOW } = load('_check/helpers');\nconst { allSeats } = load('src/seats');\nconst state = theatre();\nbuy(state, { showId: 'S1', seats: allSeats(state.shows[0].hall), customer: 'all', now: NOW });\nfor (const [who, n] of [['a', 2], ['b', 5], ['c', 1], ['d', 1]]) waitlist.join(state, 'S1', who, n, NOW);\nrefund(state, 'O0001', ['A1', 'A2', 'A3'], '2026-03-02');\nassert.deepEqual(waitlist.offer(state, 'S1', NOW).map((x) => x.customer), ['a', 'c']);\nassert.deepEqual(state.waitlist.map((x) => x.customer), ['b', 'd']);}")]
finish([(name, passed(node(code))) for name, code in CASES])
