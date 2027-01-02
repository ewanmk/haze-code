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

PRELUDE = '\nconst assert = require(\'assert/strict\');\nconst fs = require(\'fs\');\nconst path = require(\'path\');\nconst NAMES = {"dates": ["parseDate", "formatDate", "addDays", "addMonths", "daysBetween"], "query": ["PRIORITIES", "parseQuery", "matches", "compareTasks"], "store": ["Store"], "recurrence": ["parseRepeat", "nextDue", "spawnNext"], "format": ["formatTask", "formatList", "formatTags"]};\nconst load = (p) => require(path.resolve(p));\nconst lines = (p) => fs.readFileSync(p, \'utf8\').split(/\\r?\\n/);\n'

CASES = [('dates.js holds parseDate, formatDate, addDays, addMonths, daysBetween', "\nconst m = load('src/core/dates.js');\nconst c = load('src/core.js');\nfor (const n of NAMES['dates']) { assert.ok(m[n] !== undefined, n); assert.strictEqual(c[n], m[n], n); }\nconst own = fs.readFileSync('src/core/dates.js', 'utf8');\nfor (const n of NAMES['dates']) assert.match(own, new RegExp(`(function|class|const|let)\\\\s+${n}\\\\b|\\\\b${n}\\\\s*=`), n + ' must be defined here');\n"), ('query.js holds PRIORITIES, parseQuery, matches, compareTasks', "\nconst m = load('src/core/query.js');\nconst c = load('src/core.js');\nfor (const n of NAMES['query']) { assert.ok(m[n] !== undefined, n); assert.strictEqual(c[n], m[n], n); }\nconst own = fs.readFileSync('src/core/query.js', 'utf8');\nfor (const n of NAMES['query']) assert.match(own, new RegExp(`(function|class|const|let)\\\\s+${n}\\\\b|\\\\b${n}\\\\s*=`), n + ' must be defined here');\n"), ('store.js holds Store', "\nconst m = load('src/core/store.js');\nconst c = load('src/core.js');\nfor (const n of NAMES['store']) { assert.ok(m[n] !== undefined, n); assert.strictEqual(c[n], m[n], n); }\nconst own = fs.readFileSync('src/core/store.js', 'utf8');\nfor (const n of NAMES['store']) assert.match(own, new RegExp(`(function|class|const|let)\\\\s+${n}\\\\b|\\\\b${n}\\\\s*=`), n + ' must be defined here');\n"), ('recurrence.js holds parseRepeat, nextDue, spawnNext', "\nconst m = load('src/core/recurrence.js');\nconst c = load('src/core.js');\nfor (const n of NAMES['recurrence']) { assert.ok(m[n] !== undefined, n); assert.strictEqual(c[n], m[n], n); }\nconst own = fs.readFileSync('src/core/recurrence.js', 'utf8');\nfor (const n of NAMES['recurrence']) assert.match(own, new RegExp(`(function|class|const|let)\\\\s+${n}\\\\b|\\\\b${n}\\\\s*=`), n + ' must be defined here');\n"), ('format.js holds formatTask, formatList, formatTags', "\nconst m = load('src/core/format.js');\nconst c = load('src/core.js');\nfor (const n of NAMES['format']) { assert.ok(m[n] !== undefined, n); assert.strictEqual(c[n], m[n], n); }\nconst own = fs.readFileSync('src/core/format.js', 'utf8');\nfor (const n of NAMES['format']) assert.match(own, new RegExp(`(function|class|const|let)\\\\s+${n}\\\\b|\\\\b${n}\\\\s*=`), n + ' must be defined here');\n"), ('core.js only re-exports, same names', "\nassert.deepEqual(Object.keys(load('src/core.js')).sort(), Object.values(NAMES).flat().sort());\nconst code = lines('src/core.js').filter((l) => l.trim() && !l.trim().startsWith('//'));\nassert.ok(code.length <= 40 && !/\\bfunction\\b|\\bclass\\b|=>/.test(code.join('\\n')), 'core.js still has code');"), ('no circular or backward requires', '\nfor (const n of Object.keys(NAMES)) {\n  const text = fs.readFileSync(`src/core/${n}.js`, \'utf8\');\n  assert.doesNotMatch(text, /require\\([\'"](\\.\\.\\/core(\\.js)?|\\.\\.\\/core\\/index|\\.\\/index|\\.\\.?)[\'"]\\)/, n);\n}\nconst seen = new Map();\nconst visit = (n) => {\n  if (seen.get(n) === \'busy\') throw new Error(\'cycle at \' + n);\n  if (seen.get(n)) return;\n  seen.set(n, \'busy\');\n  for (const m of fs.readFileSync(`src/core/${n}.js`, \'utf8\').matchAll(/require\\([\'"]\\.\\/(\\w+)(\\.js)?[\'"]\\)/g)) visit(m[1]);\n  seen.set(n, \'ok\');\n};\nObject.keys(NAMES).forEach(visit);'), ('README layout describes the new folder', "\nconst text = fs.readFileSync('README.md', 'utf8');\nassert.ok(/core\\//.test(text) && NAMES && Object.keys(NAMES).every((n) => text.includes(n + '.js')));")]
BEHAVIOUR = {'dates behave as before': "\nconst c = require(path.resolve('src/core'));\nconst out = [];\nfor (const d of ['2026-01-31', '2028-02-29', '2026-12-31']) out.push(c.addDays(d, 40), c.addMonths(d, 1), c.addMonths(d, 13), c.daysBetween('2026-01-01', d), c.formatDate(c.parseDate(d)));\ntry { c.parseDate('2026-02-30'); } catch (e) { out.push(e.message); }\nconsole.log(JSON.stringify(out));", 'store and queries behave as before': "\nconst c = require(path.resolve('src/core'));\nconst s = new c.Store();\ns.add({ title: 'Alpha', tags: ['Home ', 'x'], due: '2026-03-01' });\ns.add({ title: 'Beta', priority: 'high', due: '2026-03-04' });\ns.add({ title: 'Gamma' });\ns.update(3, { status: 'done' });\nconst q = ['', 'tag:home', '-tag:home', 'status:done', 'due:week', 'due:overdue', 'due:none', 'priority:high', 'alp', '-a:b'];\nconst out = q.map((text) => s.query(text, '2026-03-02').map((t) => t.id));\ns.remove(1);\nout.push([...s.tagIndex()], s.query('', '2026-03-02').map((t) => t.id), s.nextId, c.PRIORITIES, c.parseQuery('-Tag:A b'));\ntry { s.add({ title: ' ' }); } catch (e) { out.push(e.message); }\nconsole.log(JSON.stringify(out));", 'repeat rules and formatting behave as before': "\nconst c = require(path.resolve('src/core'));\nconst task = { id: 4, title: 'T', status: 'open', priority: 'high', tags: ['a'], due: '2026-03-03', repeat: 'every 2 weeks', checklist: [{ text: 'x', done: true }] };\nconst out = [c.parseRepeat('monthly'), c.nextDue('2026-01-31', 'monthly'), c.spawnNext(task, '2026-03-02'), c.formatTask(task, '2026-03-02', { dateStyle: 'relative' }), c.formatTask(task, '2026-03-02'), c.formatList([], '2026-03-02'), c.formatTags(new Map([['b', [1]], ['a', [1, 2]]]))];\nconsole.log(JSON.stringify(out));", 'command line behaves as before': "\nconst os = require('os');\nconst { run } = require(path.resolve('src/cli'));\nconst file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'tl-')), 't.json');\nconst out = [];\nconst io = { out: (t) => out.push(t), err: (t) => out.push(t) };\nconst go = (...a) => out.push(run(['--file', file, '--today', '2026-03-02', ...a], io));\ngo('add', 'Bins', '--due', '2026-03-02', '--repeat', 'weekly', '--tag', 'home');\ngo('check', '1', 'green'); go('tick', '1', '1'); go('done', '1'); go('postpone', '2', '3'); go('list'); go('stats'); go('week'); go('done', '9');\nconsole.log(JSON.stringify(out), fs.readFileSync(file, 'utf8'));"}
results = [(name, passed(node(code))) for name, code in CASES]
# "Nothing else changed" only counts once something was actually moved.
moved = Path("src/core").is_dir() and any(Path("src/core").glob("*.js"))
for name, code in BEHAVIOUR.items():
    mine, theirs = node(code), node(code, cwd=ORIGINAL)
    results.append((name, moved and passed(mine) and mine == theirs))
others = [p for p in ORIGINAL.rglob("*") if p.is_file() and p.relative_to(ORIGINAL).as_posix() not in ("README.md", "src/core.js")]
same = all(Path(p.relative_to(ORIGINAL)).is_file()
           and Path(p.relative_to(ORIGINAL)).read_bytes().replace(b"\r\n", b"\n") == p.read_bytes().replace(b"\r\n", b"\n")
           for p in others)
results.append(("other files untouched", moved and same))
finish(results)
