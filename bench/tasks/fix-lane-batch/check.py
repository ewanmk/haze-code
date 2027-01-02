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

PRELUDE = '\nconst assert = require(\'assert/strict\');\nconst fs = require(\'fs\');\nconst os = require(\'os\');\nconst path = require(\'path\');\nconst dir = fs.mkdtempSync(path.join(os.tmpdir(), \'tl-\'));\nconst file = path.join(dir, \'t.json\');\nconst { run } = require(path.resolve(\'src/cli\'));\n\n// Runs a script and returns the output of the sections separated by "echo ---".\nfunction batch(text) {\n  const script = path.join(dir, \'s.txt\');\n  fs.writeFileSync(script, text);\n  const out = [];\n  const err = [];\n  const code = run([\'--file\', file, \'--today\', \'2026-03-10\', \'run\', script], { out: (t) => out.push(t), err: (t) => err.push(t) });\n  assert.equal(code, 0, err.join(\'\\n\'));\n  return out.join(\'\\n\').split(/^---$/m).map((s) => s.trim());\n}\nconst titles = (section) => [...section.matchAll(/^#\\d+ \\[.\\] (\\w+)/gm)].map((m) => m[1]);\nconst SEED = \'add alpha --tag home --due 2026-03-20\\nadd beta --tag work --due 2026-03-25\\n\';\n// Looks, changes something, looks again.\nfunction twice(look, change) {\n  const parts = batch(`${SEED}echo ---\\n${look}\\necho ---\\n${change}\\necho ---\\n${look}\\n`);\n  return [parts[1], parts[3]];\n}\n'

CASES = [('tag added', "{const [, b] = twice('list tag:urgent', 'tag 1 +urgent'); assert.deepEqual(titles(b), ['alpha']);}"), ('tag removed', "{const [a, b] = twice('list tag:home', 'tag 1 -home'); assert.deepEqual(titles(a), ['alpha']); assert.deepEqual(titles(b), []);}"), ('tag counts in stats', "{const [, b] = twice('stats', 'tag 2 +home -work'); assert.match(b, /\\+home: 2/); assert.doesNotMatch(b, /\\+work/);}"), ('renamed tag', "{const [, b] = twice('list tag:work\\nlist tag:office\\nstats', 'rename-tag work office'); assert.deepEqual(titles(b), ['beta']); assert.match(b, /\\+office: 1/); assert.doesNotMatch(b, /\\+work/);}"), ('priority changed', "{const [, b] = twice('list priority:high', 'edit 2 --priority high'); assert.deepEqual(titles(b), ['beta']);}"), ('high priority count in stats', "{const [, b] = twice('stats', 'edit 2 --priority high'); assert.match(b, /high priority: 1/);}"), ('order after a new due date', "{const [a, b] = twice('list status:open', 'edit 2 --due 2026-03-11'); assert.deepEqual(titles(a), ['alpha', 'beta']); assert.deepEqual(titles(b), ['beta', 'alpha']);}"), ('overdue after postponing', "{const [, b] = twice('list due:overdue', 'postpone 1 -15'); assert.deepEqual(titles(b), ['alpha']);}"), ('title changed', "{const [, b] = twice('list gamma', 'edit 1 --title gamma'); assert.deepEqual(titles(b), ['gamma']);}"), ('done and reopen', "{const p = batch(SEED + 'list status:done\\necho ---\\ndone 1\\necho ---\\nlist status:done\\necho ---\\nreopen 1\\necho ---\\nlist status:done\\n'); assert.deepEqual(titles(p[2]), ['alpha']); assert.deepEqual(titles(p[4]), []);}"), ('add and remove', "{const p = batch(SEED + 'list\\necho ---\\nadd gamma\\nrm 1\\necho ---\\nlist\\n'); assert.deepEqual(titles(p[2]), ['beta', 'gamma']);}"), ('changes are saved', "{batch(SEED + 'list\\ntag 1 +x\\nedit 2 --priority low\\n'); const t = JSON.parse(fs.readFileSync(file, 'utf8')).tasks; assert.deepEqual(t[0].tags, ['home', 'x']); assert.equal(t[1].priority, 'low');}"), ('tags are still tidied', "{batch(SEED + 'tag 1 +Home +NEW -nothing\\n'); assert.deepEqual(JSON.parse(fs.readFileSync(file, 'utf8')).tasks[0].tags, ['home', 'new']);}"), ('repeating task still rolls over', "{const p = batch('add bins --due 2026-03-10 --repeat weekly\\nlist status:open\\ndone 1\\necho ---\\nlist status:open\\n'); assert.match(p[1], /#2 .*due 2026-03-17/);}")]
finish([(name, passed(node(code))) for name, code in CASES])
