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

PRELUDE = '\nimport dataclasses, csv, importlib, json, os, subprocess, sys, tempfile\nfrom pathlib import Path\n\nOLD_CAT = {"suppliers": [{"id": "S001", "name": "Nordic", "lead_days": 0, "email": ""},\n                         {"id": "S002", "name": "Acme", "lead_days": 3, "email": ""}],\n  "products": [{"sku": "BLT-M8", "name": "Bolt", "category": "supplies", "unit_cost": 12, "reorder_level": 800, "supplier_id": "S001"},\n               {"sku": "HAM-01", "name": "Hammer", "category": "tools", "unit_cost": 700, "reorder_level": 5, "supplier_id": "S002"}]}\nNEW_CAT = json.loads(json.dumps(OLD_CAT).replace("supplier", "vendor"))\nOLD_MOVES = [{"sku": "BLT-M8", "quantity": 30, "date": "2026-02-02", "kind": "delivery", "key": "DN-1#1", "supplier_id": "S001", "reason": ""}]\nOLD_ORDERS = [{"number": "PO-0001", "supplier_id": "S001", "created": "2026-02-25", "lines": [{"sku": "BLT-M8", "ordered": 500, "received": 20}]}]\nroot = Path(tempfile.mkdtemp())\n\ndef data(catalogue=NEW_CAT, **files):\n    (root / "catalogue.json").write_text(json.dumps(catalogue))\n    for name, value in files.items():\n        (root / f"{name}.json").write_text(json.dumps(value))\n\ndef run(*argv):\n    r = subprocess.run([sys.executable, "-B", "-m", "stockroom.cli", "--data", str(root), *argv], capture_output=True, text=True, timeout=6)\n    assert r.returncode == 0, r.stderr\n    return r.stdout + r.stderr\n\ndef deliver(column, value, *extra):\n    path = root / "d.csv"\n    head = ["note", "line", "sku", "qty", "date", "po"] + ([column] if column else [])\n    with open(path, "w", newline="") as f:\n        w = csv.writer(f)\n        w.writerow(head)\n        w.writerow(["DN-5", "1", "BLT-M8", "7", "2026-03-03", ""] + ([value] if column else []))\n    run("import-delivery", str(path), *extra)\n    return json.loads((root / "movements.json").read_text())[-1]\n'

CASES = [('vendors module replaces the old one', '\nm = importlib.import_module("stockroom.vendors")\nassert all(hasattr(m, n) for n in ("lead_days", "ordered_for_report", "describe"))\nold = Path("stockroom/suppliers.py")\nassert not old.exists() or not any(l.startswith(("def ", "class ")) for l in old.read_text(encoding="utf-8").splitlines())'), ('classes, fields and lookups renamed', '\nfrom stockroom import models\nfrom stockroom.catalogue import Catalogue\nfrom stockroom.storage import Store\nassert not hasattr(models, "Supplier")\nfor cls in (models.Product, models.Movement, models.PurchaseOrder):\n    names = [f.name for f in dataclasses.fields(cls)]\n    assert "vendor_id" in names and "supplier_id" not in names\ndata()\nc = Catalogue.load(Store(root))\nassert type(c.vendor("s001")) is models.Vendor and c.vendors["S002"].name == "Acme" and not hasattr(c, "supplier")'), ('`vendors` command', 'data(); out = run("vendors"); assert "Nordic" in out and "Acme" in out'), ('--vendor flags', '\ndata()\nassert deliver("", "", "--vendor", "S002")["vendor_id"] == "S002"\nout = run("report", "low-stock", "--vendor", "S002")\nassert "HAM-01" in out and "BLT-M8" not in out'), ('old catalogue file loads', 'data(OLD_CAT); assert "Nordic" in run("vendors") and "BLT-M8" in run("products")'), ('old movements and orders load', '\ndata(OLD_CAT, movements=OLD_MOVES, orders=OLD_ORDERS)\nassert "480 of 500" in run("report", "on-order") and "3.60" in run("report", "valuation")'), ('files are written with the new names', '\ndata(OLD_CAT, movements=OLD_MOVES, orders=OLD_ORDERS)\nrun("order", "S002", "HAM-01=2")\ndeliver("vendor", "S001")\nfor name in ("movements", "orders"):\n    text = (root / f"{name}.json").read_text()\n    assert "vendor_id" in text and "supplier" not in text, text'), ('new config keys', '\ndata()\n(root / "config.json").write_text(json.dumps({"default_vendor_lead_days": 21, "preferred_vendor": "S001"}))\nout = run("vendors").splitlines()\nassert out[0].startswith("S001") and "21 days" in out[0], out'), ('old config keys still work', '\ndata()\n(root / "config.json").write_text(json.dumps({"default_supplier_lead_days": 21, "preferred_supplier": "S001"}))\nout = run("vendors").splitlines()\nassert out[0].startswith("S001") and "21 days" in out[0], out'), ('CSV column vendor', 'data(); assert deliver("vendor", "S002")["vendor_id"] == "S002"'), ('CSV column supplier still accepted', '\nimport stockroom.vendors\ndata(); assert deliver("supplier", "S002")["vendor_id"] == "S002"'), ('help only says vendor', '\ntext = run("--help") + "".join(run(c, "--help") for c in ("order", "import-delivery", "report"))\nassert "supplier" not in text.lower() and "vendor" in text.lower(), text'), ('docs only say vendor', '\nfiles = [Path("README.md"), *Path("docs").glob("*.md")]\ntext = {str(f): f.read_text(encoding="utf-8") for f in files}\nassert "default_vendor_lead_days" in "".join(text.values()) and "--vendor" in text["README.md"]\nfor name, body in text.items():\n    for line in body.splitlines():\n        # a sentence about the old spelling being accepted is fine\n        assert "supplier" not in line.lower() or any(w in line.lower() for w in ("old", "still", "legacy", "former")), (name, line)'), ('unrelated files and the supplies category unchanged', '\nimport stockroom.vendors\noriginal = Path(os.environ["ORIGINAL"])\nfor name in ("docs/handbook.md", "stockroom/ledger.py", "tests/test_ledger.py", "stockroom/__init__.py"):\n    assert Path(name).read_bytes().replace(b"\\r\\n", b"\\n") == (original / name).read_bytes().replace(b"\\r\\n", b"\\n"), name\nproducts = lambda base: [(p["sku"], p["name"], p["category"], p["unit_cost"]) for p in json.loads((base / "data/catalogue.json").read_text())["products"]]\nassert products(Path(".")) == products(original)')]
finish([(name, passed(python(code))) for name, code in CASES])
