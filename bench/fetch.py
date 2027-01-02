"""Build the public part of the benchmark on the bench machine (Linux): SWE-bench Verified issues from sympy and Django, and the
harder Exercism exercises from Aider's polyglot set. Only issues whose official fix passes here are kept.

    python fetch.py swe 60 | poly 40 | own        (own = the hand-made tasks next to this file)
"""
import json
import os
import random
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TASKS, SRC, ENVS = Path(os.environ.get("BENCH_TASKS", "/tasks")), Path("/opt/src"), Path("/opt/envs")
DJANGO = {"3.0": "3.8", "3.1": "3.8", "3.2": "3.8", "4.0": "3.8", "4.1": "3.9", "4.2": "3.9", "5.0": "3.11"}

SWE_CHECK = '''import json, os, re, subprocess
from pathlib import Path
c = json.loads(Path("_check/swe.json").read_text())
try:
    r = subprocess.run(c["cmd"], shell=True, capture_output=True, text=True, errors="replace", timeout=220)
    log = r.stdout + "\\n" + r.stderr
except subprocess.TimeoutExpired:
    log = ""
state = {}
for line in log.splitlines():
    line = line.strip()
    if c["repo"] == "sympy":
        m = re.match(r"(test_\\w+) (ok|F|E|f|X|s)\\b", line)
        if m:
            state[m[1]] = m[2] in ("ok", "f", "X", "s")
    else:
        m = re.match(r"(.*?) \\.\\.\\. *(ok|OK|skipped.*|FAIL|ERROR|expected failure)$", line)
        if m:
            state[m[1]] = m[2] not in ("FAIL", "ERROR")
        m = re.match(r"(FAIL|ERROR): (.*)", line)
        if m:
            state[m[2].strip()] = False
bad = [t for t in c["must_pass"] if not state.get(t)]
broke = [t for t in c["keep"] if state.get(t) is False or (t not in state and not state)]
Path(os.environ.get("SWE_STATE", os.devnull)).write_text(json.dumps(state))
print("still failing:", bad[:10], "broken:", broke[:10])
print("SCORE", int(not bad and not broke), "/ 1")
'''.replace('"SCORE", int(not bad and not broke), "/ 1"', 'f"SCORE {int(not bad and not broke)}/1"')


def sh(cmd, **k):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, **k)


def env_for(repo, version):
    name = "sympy" if repo == "sympy" else f"django{version}"
    place = ENVS / name
    if not (place / "bin" / "python").exists():
        py = "3.9" if repo == "sympy" else DJANGO[version]
        deps = "mpmath==1.3.0 pytest" if repo == "sympy" else "asgiref pytz sqlparse jinja2 pyyaml tblib pytest " + ("backports.zoneinfo tzdata" if py == "3.8" else "tzdata")
        r = sh(f"uv venv -q --python {py} {place} && uv pip install -q --python {place}/bin/python {deps}")
        assert (place / "bin" / "python").exists() and not r.returncode, r.stderr
    return place


def swe(count):
    import pandas as pd
    SRC.mkdir(parents=True, exist_ok=True)
    f = SRC / "verified.parquet"
    if not f.exists():
        sh(f"curl -sL -o {f} https://huggingface.co/datasets/princeton-nlp/SWE-bench_Verified/resolve/main/data/test-00000-of-00001.parquet")
    for r in ("sympy/sympy", "django/django"):
        if not (SRC / r.split("/")[1]).exists():
            sh(f"git clone -q https://github.com/{r} {SRC / r.split('/')[1]}")
    rows = [r for r in pd.read_parquet(f).to_dict("records") if r["repo"] == "sympy/sympy" or (r["repo"] == "django/django" and r["version"] in DJANGO)]
    random.Random(7).shuffle(rows)
    easy = [r for r in rows if r["difficulty"].startswith("<15")]
    other = [r for r in rows if not r["difficulty"].startswith("<15")]
    rows = [x for p in zip(easy, other) for x in p]                                   # half quick fixes, half harder ones
    picked = [r for r in rows if r["repo"] == "sympy/sympy"][:count * 2 // 5] + [r for r in rows if r["repo"] != "sympy/sympy"][:count * 3 // 5]
    for r in picked:
        env_for(r["repo"].split("/")[1], r["version"])
    with ThreadPoolExecutor(10) as pool:
        for name, note in pool.map(build_swe, picked):
            print(name, note, flush=True)


def build_swe(r):
    try:
        return r["instance_id"], _build_swe(r)
    except Exception as e:
        return r["instance_id"], f"skipped: {type(e).__name__} {e}"


def _build_swe(r):
    repo, tid = r["repo"].split("/")[1], "swe-" + r["instance_id"].split("__")[1]
    d, env = TASKS / tid, env_for(r["repo"].split("/")[1], r["version"])
    shutil.rmtree(d, ignore_errors=True)
    (d / "project").mkdir(parents=True)
    (d / "hidden" / "_check").mkdir(parents=True)
    sh(f"git -C {SRC / repo} archive {r['base_commit']} | tar x -C {d}/project")
    tests = re.findall(r"^diff --git a/(\S+) b/", r["test_patch"], re.M)
    if repo == "sympy":
        cmd = "python bin/test -C --verbose " + " ".join(t for t in tests if t.endswith(".py"))
        hint = "Run tests with: python bin/test path/to/test_file.py"
    else:
        mods = [t.removeprefix("tests/").removesuffix(".py").replace("/", ".") for t in tests if t.endswith(".py")]
        cmd = "python tests/runtests.py --verbosity 2 --settings=test_sqlite --parallel 1 " + " ".join(mods)
        hint = "Run tests with: python tests/runtests.py --settings=test_sqlite --parallel 1 app_label.test_module"
    # the finished tests, and a fixed copy to see that they pass with the official fix
    fixed = Path(f"/tmp/fixed-{tid}")
    shutil.rmtree(fixed, ignore_errors=True)
    shutil.copytree(d / "project", fixed, symlinks=True)
    (fixed / "t.patch").write_text(r["test_patch"])
    (fixed / "g.patch").write_text(r["patch"])
    if sh("git apply t.patch", cwd=fixed).returncode:
        raise ValueError("test patch")
    for t in tests:
        if (fixed / t).is_file():
            (d / "hidden" / t).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(fixed / t, d / "hidden" / t)
    must, keep = json.loads(r["FAIL_TO_PASS"]), json.loads(r["PASS_TO_PASS"])
    conf = {"repo": repo, "cmd": cmd, "must_pass": must, "keep": []}
    (d / "check.py").write_text(SWE_CHECK)
    states = {}
    import time
    for label in ("before", "after"):
        (fixed / "_check").mkdir(exist_ok=True)
        (fixed / "_check" / "swe.json").write_text(json.dumps(conf))
        if label == "after" and sh("git apply g.patch", cwd=fixed).returncode:
            raise ValueError("gold patch")
        t0 = time.time()
        sh(f"python {d}/check.py", cwd=fixed, env={"PATH": f"{env}/bin:/usr/local/bin:/usr/bin:/bin", "PYTHONPATH": str(fixed), "SWE_STATE": f"/tmp/{tid}.json", "HOME": "/tmp", "LANG": "C.UTF-8"})
        states[label], took = json.loads(Path(f"/tmp/{tid}.json").read_text()), time.time() - t0
    shutil.rmtree(fixed)
    if all(states["before"].get(t) for t in must) or not all(states["after"].get(t) for t in must) or took > 75:
        shutil.rmtree(d)
        return f"dropped (fix passes {sum(bool(states['after'].get(t)) for t in must)}/{len(must)}, {took:.0f}s)"
    conf["keep"] = [t for t in keep if states["after"].get(t) and states["before"].get(t)]
    (d / "hidden" / "_check" / "swe.json").write_text(json.dumps(conf))
    for c in ("git init -q", "git add -A", "git -c user.name=dev -c user.email=dev@example.com commit -q -m start"):
        sh(c, cwd=d / "project")
    (d / "task.json").write_text(json.dumps({
        "id": tid, "suite": "swe", "weight": 3, "big": True, "folder": repo, "path": f"{env}/bin:", "env": {"PYTHONPATH": "$CWD"}, "level": r["difficulty"],
        "prompt": f"Someone reported this issue. Find the cause in this project and fix it.\n\n<issue>\n{r['problem_statement'].strip()}\n</issue>\n\n{hint}"}))
    return f"ok {r['difficulty']}, keeps {len(conf['keep'])}, {took:.0f}s"


POLY_CHECK = '''import json, re, subprocess, sys
from pathlib import Path
c = json.loads(Path("_check/poly.json").read_text())
ok = bad = 0
for f in c["tests"]:
    if c["lang"] == "javascript":
        p = Path(f)
        p.write_text(re.sub(r"\\bx(test|it|describe)\\b", r"\\1", p.read_text()))
        cmd = ["npx", "--no-install", "jest", "--json", "--outputFile=_check/out.json", f]
    else:
        cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", f]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=90)
    except subprocess.TimeoutExpired:
        continue
    if c["lang"] == "javascript":
        try:
            o = json.loads(Path("_check/out.json").read_text())
            ok += o["numPassedTests"]; bad += o["numFailedTests"]
        except (OSError, ValueError):
            pass
    else:
        g = lambda w: int((re.search(rf"(\\d+) {w}", r.stdout) or [0, 0])[1])
        ok += g("passed"); bad += g("failed") + g("errors?")
print(f"SCORE {min(ok, c['count'])}/{c['count']}")
'''


def example(text, lang):
    """The first two tests of a file. They show how the code will be called, which the instructions often leave open."""
    if lang == "python":
        import ast
        tree = ast.parse(text)
        keep = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom, ast.Assign))]
        case = next(n for n in tree.body if isinstance(n, ast.ClassDef))
        tests = [n for n in case.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test")]
        case.body = [n for n in case.body if n not in tests] + tests[:2]
        return "\n".join(ast.unparse(n) for n in keep) + "\n\n\n" + ast.unparse(case) + "\n"
    text = re.sub(r"\bx(test|it|describe)\b", r"\1", text)
    starts = [m.start() for m in re.finditer(r"^ *(?:test|it)\(", text, re.M)]
    head = text[:starts[2]] if len(starts) > 2 else text
    opened = len(re.findall(r"^ *describe\(.*=> \{$", head, re.M)) - len(re.findall(r"^ *\}\);$", head, re.M)) + len(re.findall(r"^ *(?:test|it)\(.*=> \{$", head, re.M))
    return head.rstrip() + "\n" + "});\n" * max(0, opened)


def poly(count):
    repo = SRC / "polyglot-benchmark"
    if not repo.exists():
        SRC.mkdir(parents=True, exist_ok=True)
        sh(f"git clone -q https://github.com/Aider-AI/polyglot-benchmark {repo}")
    for lang, n in (("python", count // 2), ("javascript", count - count // 2)):
        all_ = sorted((repo / lang / "exercises" / "practice").iterdir())
        random.Random(7).shuffle(all_)
        kept = 0
        for ex in all_:
            if kept >= n:
                break
            files = json.loads((ex / ".meta" / "config.json").read_text())["files"]
            d = TASKS / f"poly-{lang[:2]}-{ex.name}"
            shutil.rmtree(d, ignore_errors=True)
            (d / "project").mkdir(parents=True)
            (d / "hidden" / "_check").mkdir(parents=True)
            text = "".join(p.read_text() + "\n" for p in (ex / ".docs" / "introduction.md", ex / ".docs" / "instructions.md", ex / ".docs" / "instructions.append.md") if p.exists())
            (d / "project" / "INSTRUCTIONS.md").write_text(text)
            for f in files["solution"]:
                shutil.copy(ex / f, d / "project" / f)
            extra = [x for x in ("package.json", "babel.config.js") if (ex / x).exists()] if lang == "javascript" else []
            for x in extra:
                shutil.copy(ex / x, d / "project" / x)
            if lang == "javascript":
                (d / "project" / "node_modules").symlink_to("/opt/jsdeps/node_modules")
            for f in files["test"]:
                shutil.copy(ex / f, d / "hidden" / f)
            (d / "check.py").write_text(POLY_CHECK)
            # the example solution tells how many tests there are, and that they run here
            work = Path(f"/tmp/poly-{ex.name}")
            shutil.rmtree(work, ignore_errors=True)
            shutil.copytree(d / "project", work, symlinks=True)
            shutil.copytree(d / "hidden", work, dirs_exist_ok=True)
            for s, e in zip(files["solution"], files["example"]):
                shutil.copy(ex / e, work / s)
            conf = {"lang": lang, "tests": files["test"], "count": 10 ** 6}
            (work / "_check" / "poly.json").write_text(json.dumps(conf))
            r = sh(f"{sys.executable} {d}/check.py", cwd=work)
            shutil.rmtree(work)
            got = int((re.search(r"SCORE (\d+)/", r.stdout) or [0, 0])[1])
            if got < 3:
                shutil.rmtree(d)
                print(d.name, "dropped", r.stdout[-200:], r.stderr[-300:])
                continue
            (d / "hidden" / "_check" / "poly.json").write_text(json.dumps({**conf, "count": got}))
            names, shown = ", ".join(files["solution"]), "example_test.py" if lang == "python" else "example.spec.js"
            (d / "project" / shown).write_text(example((ex / files["test"][0]).read_text(), lang))
            shutil.copytree(d / "project", work, symlinks=True)
            for s, e in zip(files["solution"], files["example"]):
                shutil.copy(ex / e, work / s)
            r = sh(f"{sys.executable} -m pytest -q -p no:cacheprovider {shown}" if lang == "python" else f"npx --no-install jest {shown}", cwd=work)
            shutil.rmtree(work)
            if r.returncode:
                print(d.name, "example doesn't run", (r.stdout + r.stderr)[-300:])
                (d / "project" / shown).unlink()
            (d / "task.json").write_text(json.dumps({
                "id": d.name, "suite": "poly", "prompt": f"Do the exercise in INSTRUCTIONS.md: complete {names}. " + (f"{shown} shows how the code will be used; "
                "the real tests check much more. " if (d / "project" / shown).exists() else "") + "Only the standard library, no packages."}))
            kept += 1
            print(d.name, "ok", got, flush=True)


def own():
    for t in sorted((Path(__file__).resolve().parent / "tasks").glob("*/task.json")):
        d = TASKS / t.parent.name
        shutil.rmtree(d, ignore_errors=True)
        shutil.copytree(t.parent, d)
        shutil.rmtree(d / "solution", ignore_errors=True)
        (d / "solution.txt").unlink(missing_ok=True)
        if (d / "project").is_dir() and any((d / "project").iterdir()):
            for c in ("git init -q", "git add -A", "git -c user.name=dev -c user.email=dev@example.com commit -q -m start"):
                sh(c, cwd=d / "project")
        print(d.name, "ok")


if __name__ == "__main__":
    TASKS.mkdir(parents=True, exist_ok=True)
    {"swe": lambda: swe(int(sys.argv[2])), "poly": lambda: poly(int(sys.argv[2])), "own": own}[sys.argv[1]]()
