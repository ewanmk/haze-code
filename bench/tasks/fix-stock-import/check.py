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

PRELUDE = '\nimport csv, json, subprocess, sys, tempfile\nfrom pathlib import Path\n\nCATALOGUE = {\n  "suppliers": [{"id": "S001", "name": "Nordic", "lead_days": 5, "email": ""}],\n  "products": [\n    {"sku": "BLT-M8", "name": "Bolt", "category": "fasteners", "unit_cost": 12, "reorder_level": 800, "supplier_id": "S001"},\n    {"sku": "NUT-M8", "name": "Nut", "category": "fasteners", "unit_cost": 4, "reorder_level": 800, "supplier_id": "S001"}]}\nORDERS = [{"number": "PO-0001", "supplier_id": "S001", "created": "2026-02-25", "lines": [\n    {"sku": "BLT-M8", "ordered": 1000, "received": 0}, {"sku": "NUT-M8", "ordered": 900, "received": 0}]}]\n\nroot = Path(tempfile.mkdtemp())\n(root / "catalogue.json").write_text(json.dumps(CATALOGUE))\n(root / "orders.json").write_text(json.dumps(ORDERS))\n\ndef run(*argv):\n    r = subprocess.run([sys.executable, "-B", "-m", "stockroom.cli", "--data", str(root), *argv], capture_output=True, text=True, timeout=6)\n    assert r.returncode == 0, r.stderr\n    return r.stdout + r.stderr\n\ndef deliver(*rows):\n    path = root / "d.csv"\n    with open(path, "w", newline="") as f:\n        w = csv.writer(f)\n        w.writerow(["note", "line", "sku", "qty", "date", "po", "supplier"])\n        for note, line, sku, qty in rows:\n            w.writerow([note, line, sku, qty, "2026-03-03", "PO-0001", "S001"])\n    return run("import-delivery", str(path))\n\ndef stock(sku):\n    return sum(m["quantity"] for m in json.loads((root / "movements.json").read_text()) if m["sku"] == sku)\n\ndef received(sku):\n    for line in json.loads((root / "orders.json").read_text())[0]["lines"]:\n        if line["sku"] == sku:\n            return line["received"]\n\nNOTE = [("DN-7", "1", "BLT-M8", "250"), ("DN-7", "2", "NUT-M8", "400")]\nMESSY = [(" dn-7", "01", "blt-m8", "0250"), ("Dn-7 ", " 2 ", " nut-m8", "400")]\n'

CASES = [('same file twice: stock', "deliver(*NOTE); deliver(*NOTE); assert (stock('BLT-M8'), stock('NUT-M8')) == (250, 400)"), ('same file twice: order received', "deliver(*NOTE); deliver(*NOTE); assert (received('BLT-M8'), received('NUT-M8')) == (250, 400)"), ('same file twice: on-order report', "deliver(*NOTE); once = run('report', 'on-order'); deliver(*NOTE); assert run('report', 'on-order') == once and '750 of 1000' in once"), ('re-export with other spelling: stock', "deliver(*NOTE); deliver(*MESSY); assert (stock('BLT-M8'), stock('NUT-M8')) == (250, 400)"), ('re-export with other spelling: order', "deliver(*NOTE); deliver(*MESSY); assert (received('BLT-M8'), received('NUT-M8')) == (250, 400)"), ('messy first, clean second', "deliver(*MESSY); deliver(*NOTE); assert (stock('BLT-M8'), stock('NUT-M8'), received('BLT-M8')) == (250, 400, 250)"), ('re-export is reported as already booked', "deliver(*NOTE); assert 'booked 0, already booked 2' in deliver(*MESSY)"), ('two equal lines on one note both count', "deliver(('DN-8', '1', 'NUT-M8', '400'), ('DN-8', '2', 'NUT-M8', '400')); assert (stock('NUT-M8'), received('NUT-M8')) == (800, 800)"), ('added line: only it is booked on the order', "deliver(*NOTE); deliver(*NOTE, ('DN-7', '3', 'BLT-M8', '100')); assert (stock('BLT-M8'), received('BLT-M8'), received('NUT-M8')) == (350, 350, 400)"), ('line repeated inside one file', "deliver(NOTE[0], NOTE[0]); assert (stock('BLT-M8'), received('BLT-M8')) == (250, 250)"), ('same line numbers on different notes', "deliver(*NOTE); deliver(('DN-9', '1', 'BLT-M8', '250'), ('DN-9', '2', 'NUT-M8', '400')); assert (stock('BLT-M8'), received('BLT-M8')) == (500, 500)"), ('adjustments are still booked every time', "deliver(*NOTE); run('adjust', 'BLT-M8', '-1'); run('adjust', 'BLT-M8', '-1'); assert stock('BLT-M8') == 248"), ('bad rows are warned about and not counted', "out = deliver(('DN-7', '1', 'NOPE', '5'), NOTE[1]); assert 'warning' in out and received('NUT-M8') == 400 and received('BLT-M8') == 0")]
finish([(name, passed(python(code))) for name, code in CASES])
