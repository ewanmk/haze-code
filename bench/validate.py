"""Check the hand-made tasks themselves: the untouched project must score low and the reference solution full marks.

    python bench/validate.py [id ...]
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TASKS = Path(__file__).resolve().parent / "tasks"


def score(task: Path, solved: bool) -> tuple[float, str]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        work, original, final = tmp / "work", tmp / "original", tmp / "final.txt"
        for d in (work, original):
            d.mkdir()
            if (task / "project").is_dir():
                shutil.copytree(task / "project", d, dirs_exist_ok=True)
        if solved and (task / "solution").is_dir():
            shutil.copytree(task / "solution", work, dirs_exist_ok=True)
        answer = task / "solution.txt"
        final.write_text(answer.read_text(encoding="utf-8") if solved and answer.is_file() else "", encoding="utf-8")
        (tmp / "transcript.json").write_text("[]", encoding="utf-8")
        if (task / "hidden").is_dir():
            shutil.copytree(task / "hidden", work, dirs_exist_ok=True)
        env = {**os.environ, "FINAL": str(final), "ORIGINAL": str(original), "TRANSCRIPT": str(tmp / "transcript.json"),
               "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
        r = subprocess.run([sys.executable, str(task / "check.py")], cwd=work, env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        last = (r.stdout.strip().splitlines() or [""])[-1]
        try:
            got, of = last.removeprefix("SCORE ").split("/")
            return float(got) / float(of), r.stdout + r.stderr
        except ValueError:
            return -1, r.stdout + r.stderr


if __name__ == "__main__":
    bad = 0
    for t in [TASKS / n for n in sys.argv[1:]] or sorted(p.parent for p in TASKS.glob("*/task.json")):
        meta = json.loads((t / "task.json").read_text(encoding="utf-8"))
        assert meta["id"] == t.name and (meta.get("prompt") or meta.get("prompts")), t
        (before, _), (after, log) = score(t, False), score(t, True)
        ok = 0 <= before < 0.6 and after == 1
        bad += not ok
        print(f"{'ok ' if ok else 'BAD'} {t.name:32} untouched {before:.2f}  solved {after:.2f}" + ("" if ok else "\n" + log[-1500:]))
    sys.exit(bool(bad))
