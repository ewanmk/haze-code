"""Which exercises test something nobody could know from the task?   python unfair.py   (run where the tasks are)

An exercise is left out when its hidden tests expect an exact error text that appears nowhere in what the agent gets, or
replace parts of the program with mocks. The rule is automatic, so it treats the held-out test set like the others.
"""
import ast
import json
import os
import re
from pathlib import Path

TASKS = Path(os.environ.get("BENCH_TASKS", "/tasks"))


def texts(path: Path) -> list[str]:
    t = path.read_text()
    if path.suffix == ".py":
        out = []
        for n in ast.walk(ast.parse(t)):
            if isinstance(n, ast.Call) and "exception" in ast.unparse(n) and "args" in ast.unparse(n):
                out += [a.value for a in n.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
        return out
    return [m[2] for m in re.finditer(r"toThrow(?:Error)?\(\s*(?:new \w*Error\(\s*)?(['\"`/])(.+?)\1", t, re.S)]


retired = {}
for d in sorted(TASKS.glob("poly-*")):
    told = " ".join(f.read_text(errors="replace") for f in (d / "project").rglob("*") if f.is_file())
    why = ""
    for f in json.loads((d / "hidden" / "_check" / "poly.json").read_text())["tests"]:
        f = d / "hidden" / f
        unknown = [x for x in texts(f) if x not in told]
        if unknown:
            why = f"expects the text {unknown[0]!r}"
        elif re.search(r"\bmock\b|\bpatch\(|jest\.(?:fn|mock)", f.read_text()):
            why = "uses mocks"
    if why:
        retired[d.name] = why
print(json.dumps(retired, indent=1))
