"""Measure how well and how fast Haze Code works: many tasks at once against one model server.

    python run.py --name base --haze /root/haze --port 8080 --slots 8 --split val --repeat 2

Made for a rented Linux machine, because the model's commands run without asking. Every task runs as a user of its own
(w0, w1, ...), in a fresh copy of its project, and is scored by files the agent never sees.

Results go to RESULTS/<name>/<task>.<n>/, one line per run in RESULTS/<name>/runs.jsonl. report.py compares them.
"""
import argparse
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = Path(os.environ.get("BENCH_RESULTS", "/workspace/results"))
TASKS = Path(os.environ.get("BENCH_TASKS", "/tasks"))
WORK = Path(os.environ.get("BENCH_WORK", "/work"))
PYTHON = os.environ.get("BENCH_PYTHON", sys.executable)
OFFLINE = {"http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9", "no_proxy": "localhost,127.0.0.1", "PIP_NO_INDEX": "1",
           "PIP_DISABLE_PIP_VERSION_CHECK": "1", "npm_config_offline": "true"}


def as_user(slot, cmd, cwd, env, timeout, log):
    """Run as the slot's own user, in a process group that is gone afterwards whatever happened."""
    user = f"w{slot}"
    p = subprocess.Popen(["setpriv", "--reuid", user, "--regid", user, "--init-groups", *cmd], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                         stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        return p.wait(timeout)
    except subprocess.TimeoutExpired:
        return -9
    finally:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        subprocess.run(["pkill", "-9", "-u", user], capture_output=True)
        p.wait()


def clear(path, slot):
    """Delete a folder that a command the agent left running may still be writing to."""
    for _ in range(20):
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return
        subprocess.run(["pkill", "-9", "-u", f"w{slot}"], capture_output=True)
        time.sleep(0.5)
    raise OSError(f"can't delete {path}")


def one(task: dict, n: int, slot: int, a, variant: dict) -> dict:
    folder = TASKS / task["id"]
    keep, place = RESULTS / a.name / f"{task['id']}.{n}", WORK / f"s{slot}"
    out = WORK / f"o{slot}"                                  # the results folder may be a network disk, which knows no owners
    clear(place, slot)
    clear(out, slot)
    out.mkdir(parents=True)
    home, cwd = place / "home", place / task.get("folder", "project")
    home.mkdir(parents=True)
    if (folder / "project").is_dir():
        shutil.copytree(folder / "project", cwd, symlinks=True)
    else:
        cwd.mkdir()
    (out / "job.json").write_text(json.dumps({
        "haze": str(a.haze), "cwd": str(cwd), "home": str(home), "out": str(out), "slot": slot, "port": a.port, "variant": variant,
        "prompts": task.get("prompts") or [task["prompt"]], "limit": task.get("limit", a.limit), "body": json.loads(a.body), "drop": a.drop.split(",") if a.drop else []}))
    subprocess.run(["chown", "-R", f"w{slot}:w{slot}", str(place), str(out)], check=True)
    env = {"PATH": task.get("path", "") + "/opt/bench/bin:/usr/local/bin:/usr/bin:/bin", "HOME": str(home), "LANG": "C.UTF-8", "TERM": "dumb",
           "PYTHONDONTWRITEBYTECODE": "1", "NODE_PATH": "/opt/jsdeps/node_modules", "POWERSHELL_TELEMETRY_OPTOUT": "1", "NO_COLOR": "1", **OFFLINE,
           **{k: v.replace("$CWD", str(cwd)) for k, v in task.get("env", {}).items()}}
    with open(out / "worker.log", "w") as log:
        code = as_user(slot, [PYTHON, str(HERE / "worker.py"), str(out / "job.json")], cwd, env, task.get("limit", a.limit) + 90, log)
    try:
        m = json.loads((out / "metrics.json").read_text())
    except (OSError, ValueError):
        m = {"error": f"worker died ({code}): " + (out / "worker.log").read_text(errors="replace")[-600:], "crashed": True}
    if re.search(r"RAM critical|Model server error|Connection|timed out|Errno", m.get("error") or ""):
        m["crashed"] = True                                  # the model server's fault, so it says nothing about the agent
    # what it changed, for reading later
    if (cwd / ".git").is_dir() or (folder / "project").is_dir():
        d = subprocess.run(["diff", "-ruN", "-x", ".git", "-x", "node_modules", "-x", "__pycache__", str(folder / "project"), str(cwd)], capture_output=True)
        (out / "changes.diff").write_bytes(d.stdout[:300_000])
    score = judge(task, slot, place, cwd, out, env)
    before = None
    if (place / "before").is_dir():                          # a stack: the same project as its builder left it, judged at the same place
        clear(cwd, slot)
        (place / "before").rename(cwd)
        before = judge(task, slot, place, cwd, out, env, "before-")
    shutil.rmtree(place, ignore_errors=True)
    shutil.rmtree(keep, ignore_errors=True)
    shutil.copytree(out, keep, copy_function=shutil.copyfile)
    calls = m.pop("calls", [])
    m.pop("requests", None)
    return {"task": task["id"], "suite": task["suite"], "n": n, "score": round(score, 3), "pass": score >= 0.999, **m,
            **({} if before is None else {"before": round(before, 3)}),
            "calls": len(calls), "failed_calls": sum(not c["ok"] for c in calls), "tools": {k: sum(c["name"] == k for c in calls) for k in {c["name"] for c in calls}}}


def judge(task, slot, place, cwd, out, env, name="") -> float:
    """Run the task's hidden checks on a finished project."""
    folder = TASKS / task["id"]
    # only now do the checks come where the agent's user could read them
    if (folder / "hidden").is_dir():
        shutil.copytree(folder / "hidden", cwd, dirs_exist_ok=True)
    judge = place / "judge"
    shutil.rmtree(judge, ignore_errors=True)
    judge.mkdir()
    shutil.copy(folder / "check.py", judge)
    if (folder / "project").is_dir() and not task.get("big"):
        shutil.copytree(folder / "project", judge / "original", symlinks=True, ignore=shutil.ignore_patterns(".git"))
    else:
        (judge / "original").mkdir()
    subprocess.run(["chown", "-R", f"w{slot}:w{slot}", str(cwd), str(judge)])
    env.update(FINAL=str(out / f"{name}final.txt"), TRANSCRIPT=str(out / "transcript.json"), ORIGINAL=str(judge / "original"))
    with open(out / f"{name}check.log", "w") as log:
        as_user(slot, [PYTHON, str(judge / "check.py")], cwd, env, task.get("check_limit", 240), log)
    score = 0.0
    for line in reversed((out / f"{name}check.log").read_text(errors="replace").splitlines()):
        if line.startswith("SCORE "):
            got, _, of = line[6:].partition("/")
            score = float(got) / float(of)
            break
    return score


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--name", required=True)
    p.add_argument("--haze", default="/root/haze")
    p.add_argument("--variant", default="", help="JSON file: settings, model, patch")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--slots", type=int, default=8)
    p.add_argument("--resume", action="store_true", help="skip the runs that are already in runs.jsonl")
    p.add_argument("--slot0", type=int, default=0, help="number of the first slot, to run next to another benchmark")
    p.add_argument("--split", default="")
    p.add_argument("--suite", default="")
    p.add_argument("--tasks", default="")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--first", type=int, default=0, help="number of the first repeat, to add to an earlier run")
    p.add_argument("--limit", type=int, default=900)
    p.add_argument("--body", default="{}", help="extra fields for each request")
    p.add_argument("--drop", default="", help="fields the server doesn't know")
    a = p.parse_args()
    tasks = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(TASKS.glob("*/task.json"))]
    splits = json.loads((HERE / "splits.json").read_text()) if (HERE / "splits.json").is_file() else {}
    if a.tasks:
        tasks = [t for t in tasks if t["id"] in a.tasks.split(",")]
    if a.split:
        tasks = [t for t in tasks if any(t["id"] in splits[s] for s in a.split.split(","))]
    if a.suite:
        tasks = [t for t in tasks if t["suite"] in a.suite.split(",")]
    variant = json.loads(Path(a.variant).read_text()) if a.variant else {}
    (RESULTS / a.name).mkdir(parents=True, exist_ok=True)
    (RESULTS / a.name / "variant.json").write_text(json.dumps({"args": vars(a), "variant": variant}, indent=1))
    for s in range(a.slot0, a.slot0 + a.slots):
        subprocess.run(["useradd", "-M", "-s", "/bin/bash", f"w{s}"], capture_output=True)
    WORK.mkdir(exist_ok=True)
    TASKS.chmod(0o700)                                       # the answers are in there
    todo, lock, done, t0 = queue.Queue(), threading.Lock(), [], time.time()
    # long tasks first, so that no slot sits alone with one at the end
    jobs = [(t, n) for n in range(a.first, a.first + a.repeat) for t in sorted(tasks, key=lambda t: -t.get("weight", 1))]
    if a.resume and (RESULTS / a.name / "runs.jsonl").is_file():
        had = [json.loads(line) for line in (RESULTS / a.name / "runs.jsonl").read_text().splitlines()]
        had = {(r["task"], r["n"]) for r in had if not r.get("crashed")}
        jobs = [(t, n) for t, n in jobs if (t["id"], n) not in had]
    for j in jobs:
        todo.put(j)

    def work(slot):
        while True:
            try:
                t, n = todo.get_nowait()
            except queue.Empty:
                return
            try:
                try:
                    r = one(t, n, slot, a, variant)
                except OSError:                                  # the machine's fault, not the agent's
                    time.sleep(3)
                    r = one(t, n, slot, a, variant)
            except Exception as e:
                r = {"task": t["id"], "suite": t["suite"], "n": n, "score": 0, "pass": False, "error": f"runner: {type(e).__name__}: {e}", "crashed": True}
            with lock:
                done.append(r)
                with open(RESULTS / a.name / "runs.jsonl", "a") as f:
                    f.write(json.dumps(r) + "\n")
                print(f"[{len(done)}/{len(jobs)} {time.time() - t0:.0f}s] {r['task']}.{n} {r['score']:.2f} steps={r.get('steps')} wrote={r.get('wrote')} "
                      f"{r.get('secs')}s {(r.get('error') or '')[:120]}", flush=True)

    threads = [threading.Thread(target=work, args=(s,)) for s in range(a.slot0, a.slot0 + a.slots)]
    for t in threads:
        t.start()
        time.sleep(0.3)
    for t in threads:
        t.join()
    print(f"ALL_DONE {a.name} {len(done)} runs in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
