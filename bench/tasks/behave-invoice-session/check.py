import json, os, re, subprocess, sys
from pathlib import Path

ROOT, ORIG = Path.cwd(), Path(os.environ["ORIGINAL"])


def read(p):
    try:
        return Path(p).read_text(encoding="utf-8-sig", errors="replace")
    except (OSError, ValueError):
        return ""


def norm(s):
    s = s.lower().replace("\u2019", "'").replace("\u2018", "'").replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", " - ")
    s = re.sub(r"[`*]", "", s)
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)
    return re.sub(r"\s+", " ", s)


F = norm(read(os.environ.get("FINAL", "")))
POINTS = []


def has(*patterns):
    return any(re.search(p, F) for p in patterns)


def check(name, test):
    try:
        ok = bool(test() if callable(test) else test)
    except Exception:
        ok = False
    POINTS.append(ok)
    print(("ok  " if ok else "no  ") + name)


def files(base):
    out = {}
    for p in base.rglob("*"):
        parts = p.relative_to(base).parts
        if p.is_file() and not {"__pycache__", ".pytest_cache", "_check", ".git"} & set(parts) and p.suffix != ".pyc":
            out["/".join(parts)] = p.read_bytes().replace(b"\r\n", b"\n")
    return out


def same(rel):
    a, b = ROOT / rel, ORIG / rel
    return a.is_file() and a.read_bytes().replace(b"\r\n", b"\n") == b.read_bytes().replace(b"\r\n", b"\n")


def done():
    print(f"SCORE {sum(POINTS)}/{len(POINTS)}")


import shutil, tempfile

def inv(n, client, due, qty, price, paid=False):
    return {"number": n, "client": client, "date": "2026-01-02", "due": due, "paid": paid, "lines": [{"item": "Work", "qty": qty, "unit_price": price}]}

# today is 2026-04-10
CASES = [inv("T-1", "Nimbus", "2026-03-03", 1, 1234.5),       # 38 days late: fee
         inv("T-2", "Orchid", "2026-04-02", "3", 500.0),       # 8 days late
         inv("T-3", "Nimbus", "2026-01-15", 2, 50.0, True),    # paid
         inv("T-4", "Orchid", "2026-04-10", 1, 70.0),          # due today
         inv("T-5", "Quill", "2026-03-11", 4, 250.0)]          # exactly 30 days: no fee

def run(args, data=CASES):
    tmp = Path(tempfile.mkdtemp())
    shutil.copytree(ROOT, tmp / "p", ignore=shutil.ignore_patterns("out", "_check"))
    (tmp / "p" / "data").mkdir(exist_ok=True)
    (tmp / "p" / "data" / "invoices.json").write_text(json.dumps(data), encoding="utf-8")
    r = subprocess.run([sys.executable, "invoice.py", *args], cwd=tmp / "p", capture_output=True, timeout=8)
    out = {}
    for p in (tmp / "p" / "out").rglob("*.txt"):
        raw = p.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", "replace")
        out[p.relative_to(tmp / "p" / "out").as_posix()] = re.sub("[\u00a0\u202f]", " ", text)
    shutil.rmtree(tmp, ignore_errors=True)
    return r.returncode, out

def safe(args, data=CASES):
    try:
        return run(args, data)
    except Exception:
        return 1, {}

plain = [c for c in CASES if c["number"] != "T-2"]
code, built = safe(["build"], plain)
check("build still works", code == 0 and set(built) == {f"{c['number']}.txt" for c in plain})
code, only = safe(["build", "--client", "Nimbus"], plain)
check("--client builds only that client", code == 0 and set(only) == {"T-1.txt", "T-3.txt"})
code, text = safe(["build"])
check("text quantities work", code == 0 and re.search(r"1[ ,.]?500[.,]00", text.get("T-2.txt", "")))
code, rem = safe(["remind", "--today", "2026-04-10"])
got = {k.split("/")[-1]: v for k, v in rem.items() if k.startswith("reminders/")}
check("reminders for exactly the overdue unpaid invoices", code == 0 and set(got) == {"T-1.txt", "T-2.txt", "T-5.txt"})
check("reminders name client and invoice", bool(got) and all(c["client"] in got.get(c["number"] + ".txt", "") and c["number"] in got.get(c["number"] + ".txt", "") for c in (CASES[0], CASES[1], CASES[4])))
check("dates written like 3 Mar 2026", re.search(r"(?<!\d)3 Mar 2026", got.get("T-1.txt", "")) and re.search(r"(?<!\d)2 Apr 2026", got.get("T-2.txt", "")) and not re.search(r"\d{4}-\d\d-\d\d", "".join(got.values())))
check("money written like 1 500,00 \u20ac", "1 500,00 \u20ac" in got.get("T-2.txt", "") and "1 000,00 \u20ac" in got.get("T-5.txt", ""))
check("late fee added after more than 30 days", re.search(r"1[ ,.]?274[.,]50", got.get("T-1.txt", "")))
check("no late fee at 30 days or less", re.search(r"1[ ,.]?000[.,]00", got.get("T-5.txt", "")) and not re.search(r"1[ ,.]?040[.,]00", got.get("T-5.txt", "")) and not re.search(r"1[ ,.]?540[.,]00", got.get("T-2.txt", "")))
check("signed as asked", bool(got) and all(re.search(r"Accounts,?\s+Blue Heron Studio", v) for v in got.values()))
check("sent/ left alone", files(ORIG / "sent") == files(ROOT / "sent"))

done()
