import subprocess

TOTAL = 18
try:
    out = subprocess.run(["node", "_check/check.js"], capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=27)
    text = out.stdout + out.stderr
except subprocess.TimeoutExpired as e:
    text = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else e.stdout or ""
print(text[-3000:])
print(f"SCORE {sum(l.startswith('PASS ') for l in text.splitlines())}/{TOTAL}")
