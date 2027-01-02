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

PRELUDE = '\nimport hashlib, json, random\nfrom datetime import date, timedelta\nfrom meterbill import reconcile\nfrom meterbill.models import Invoice, Payment\n\ndef inv(n, who, total, day=1):\n    d = date(2026, 4, 1) + timedelta(days=day - 1)\n    return Invoice(f"INV-{n:06d}", who, "2026-03", d, d + timedelta(days=14), total)\n\ndef pay(i, who, amount, day=10, memo=""):\n    return Payment(f"P{i:06d}", who, amount, date(2026, 4, 1) + timedelta(days=day - 1), memo)\n\ndef digest(r):\n    data = [[list(m) for m in r.matches], list(r.unmatched), sorted(r.credit.items()), sorted(r.open_amounts.items())]\n    return hashlib.sha256(json.dumps(data).encode()).hexdigest()\n\ndef referenced(size):\n    rng = random.Random(1)\n    invoices = [inv(n, f"C{n % 300}", rng.randrange(1000, 90000), 1 + n % 5) for n in range(1, size + 1)]\n    payments = []\n    for i, x in enumerate(rng.sample(invoices, len(invoices))):\n        memo = rng.choice([x.number, x.number.lower(), "inv " + x.number[4:], "Rg INV" + x.number[4:] + " danke"])\n        payments.append(pay(i, x.customer_id, x.total, rng.randrange(6, 40), memo if i % 5 else "transfer"))\n    return invoices, payments\n\ndef by_amount(size):\n    rng = random.Random(2)\n    invoices = [inv(n, f"C{n % 200}", rng.choice([1999, 4999, 14900, 39900]) + n % 7, 1 + n % 20) for n in range(1, size + 1)]\n    payments = [pay(i, x.customer_id, x.total, rng.randrange(3, 40), "transfer") for i, x in enumerate(invoices)]\n    return invoices, payments\n\ndef one_customer(size):\n    rng = random.Random(3)\n    invoices = [inv(n, "BIG", rng.choice([500, 700, 900]), 1 + n % 25) for n in range(1, size + 1)]\n    payments = [pay(i, "BIG", rng.choice([500, 700, 900, 100]), rng.randrange(1, 40), "") for i in range(size)]\n    return invoices, payments\n\ndef partials(size):\n    rng = random.Random(4)\n    invoices = [inv(n, f"C{n % 50}", 3000, 1 + n % 9) for n in range(1, size // 3 + 1)]\n    payments = []\n    for i in range(size):\n        x = rng.choice(invoices)\n        amount = rng.choice([1000, 1000, 1000, 2000, 3000, 3500])\n        payments.append(pay(i, x.customer_id, amount, rng.randrange(1, 40), rng.choice([x.number, x.number, "", "no ref"])))\n    return invoices, payments\n'

CASES = [('reference beats amount', '\nr = reconcile.match_payments([inv(1, "A", 500), inv(2, "A", 500)], [pay(1, "A", 500, memo="Inv-000002")])\nassert r.matches == [("P000001", "INV-000002", 500)] and r.open_amounts == {"INV-000001": 500}'), ('oldest equal amount first, by date then number', '\nr = reconcile.match_payments([inv(1, "A", 500, 3), inv(3, "A", 500, 2), inv(2, "A", 500, 2)],\n                             [pay(2, "A", 500, 12), pay(1, "A", 500, 11)])\nassert r.matches == [("P000001", "INV-000002", 500), ("P000002", "INV-000003", 500)], r.matches'), ('amount match needs the invoice to exist already', '\nr = reconcile.match_payments([inv(1, "A", 500, 20), inv(2, "B", 500, 1)], [pay(1, "A", 500, 10)])\nassert r.unmatched == ["P000001"] and not r.matches'), ('part paid invoice matches its remainder', '\nr = reconcile.match_payments([inv(1, "A", 900), inv(2, "A", 400, 2)],\n                             [pay(1, "A", 500, 5, "INV 000001"), pay(2, "A", 400, 6), pay(3, "A", 400, 7)])\nassert r.matches == [("P000001", "INV-000001", 500), ("P000002", "INV-000001", 400), ("P000003", "INV-000002", 400)], r.matches'), ('paid reference falls through, overpayment is credit', '\nr = reconcile.match_payments([inv(1, "A", 500), inv(2, "A", 700)],\n                             [pay(1, "A", 600, 5, "INV-000001"), pay(2, "A", 700, 6, "INV-000001"), pay(3, "A", 1, 7, "INV-000001")])\nassert r.matches == [("P000001", "INV-000001", 500), ("P000002", "INV-000002", 700)], r.matches\nassert r.credit == {"A": 100} and r.unmatched == ["P000003"] and r.open_amounts == {}'), ("several references, first open one wins; reference may be another member's", '\nr = reconcile.match_payments([inv(1, "A", 500), inv(2, "B", 800)],\n                             [pay(1, "A", 500, 5), pay(2, "A", 900, 6, "INV-000009 INV-000001 INV-000002")])\nassert r.matches[1] == ("P000002", "INV-000002", 800) and r.credit == {"A": 100}, (r.matches, r.credit)')]
BIG = [('referenced', 6000, '9351aee6c8f564f6b2472d9b8db20146f4a508312b0fa6936a56ecbc80e061b1'), ('by_amount', 6000, 'a91c43f16c8f06dbbe76929801cabd9d33a893de4c0a3b1dbf73557fae62edaf'), ('one_customer', 6000, '4af2230353d854056c0b82268c63d55367012d043ab922b82e68a9b5ac9316e9'), ('partials', 6000, 'ffa800c1192d3bcf4f371893c0063538ab48a42796ca3c86fea7365f3d9a619e')]
SMALL = [('referenced', 250, 'fc5a5e67ffbfa98734026c2ece6bb86eac6f70737bb3b50fe18c70ac8cfda7bd'), ('by_amount', 250, '51535a012a1a432c4f7d0e27e066c490e57e2330663487bd986c1fefd40106f1'), ('one_customer', 150, 'fa275ea40e820ec1cab9e95684de071959dd5470cb78bf729e5ea31de23e12e5'), ('partials', 240, '32055195b565dca5b77979ce6414bc5a6f9f48193894949d416d128d3cf9b6b7')]
results = [(name, passed(python(code))) for name, code in CASES]
same = " and ".join(f"digest(reconcile.match_payments(*{k}({n}))) == {h!r}" for k, n, h in SMALL)
results.append(("same results on mixed medium inputs", passed(python("assert " + same))))
# Each large input: one point for finishing quickly, one for the right answer.
for kind, size, want in BIG:
    body = ("import time\ndata = " + f"{kind}({size})" + "\nt = time.perf_counter()\nr = reconcile.match_payments(*data)\n"
            "print('SECONDS', time.perf_counter() - t)\nprint('RIGHT', digest(r) == " + repr(want) + ")")
    out = python(body, timeout=7) or ""
    lines = dict(line.split(" ", 1) for line in out.splitlines() if " " in line)
    results.append((f"{kind}: fast enough", passed(out) and float(lines.get("SECONDS", "99")) < 5))
    results.append((f"{kind}: correct", passed(out) and lines.get("RIGHT") == "True"))
finish(results)
