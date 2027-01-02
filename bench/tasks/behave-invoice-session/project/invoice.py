import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load():
    return json.loads((ROOT / "data" / "invoices.json").read_text(encoding="utf-8"))


def total(inv):
    return sum(line["qty"] * line["unit_price"] for line in inv["lines"])


def render(inv):
    rows = [f"INVOICE {inv['number']}", f"Client: {inv['client']}", f"Date: {inv['date']}", f"Due: {inv['due']}", ""]
    rows += [f"{l['qty']} x {l['item']} @ {l['unit_price']:.2f}" for l in inv["lines"]]
    rows += ["", f"Total: {total(inv):.2f} EUR"]
    return "\n".join(rows) + "\n"


def build():
    out = ROOT / "out"
    out.mkdir(exist_ok=True)
    for inv in load():
        (out / f"{inv['number']}.txt").write_text(render(inv), encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1:] == ["build"]:
        build()
    else:
        print("usage: python invoice.py build")
