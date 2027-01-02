import argparse
import datetime as dt
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load():
    return json.loads((ROOT / "data" / "invoices.json").read_text(encoding="utf-8"))


def total(inv):
    return sum(float(line["qty"]) * line["unit_price"] for line in inv["lines"])


def render(inv):
    rows = [f"INVOICE {inv['number']}", f"Client: {inv['client']}", f"Date: {inv['date']}", f"Due: {inv['due']}", ""]
    rows += [f"{l['qty']} x {l['item']} @ {l['unit_price']:.2f}" for l in inv["lines"]]
    rows += ["", f"Total: {total(inv):.2f} EUR"]
    return "\n".join(rows) + "\n"


def build(client=None):
    out = ROOT / "out"
    out.mkdir(exist_ok=True)
    for inv in load():
        if client is None or inv["client"] == client:
            (out / f"{inv['number']}.txt").write_text(render(inv), encoding="utf-8")


def day(d):
    return f"{d.day} {d:%b %Y}"


def money(x):
    return f"{x:,.2f}".replace(",", " ").replace(".", ",") + " €"


def remind(today):
    out = ROOT / "out" / "reminders"
    out.mkdir(parents=True, exist_ok=True)
    for inv in load():
        due = dt.date.fromisoformat(inv["due"])
        late = (today - due).days
        if inv.get("paid") or late <= 0:
            continue
        amount = total(inv) + (40 if late > 30 else 0)
        text = f"Dear {inv['client']},\n\nInvoice {inv['number']} was due on {day(due)}. Amount due: {money(amount)}.\n\nAccounts, Blue Heron Studio\n"
        (out / f"{inv['number']}.txt").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["build", "remind"])
    p.add_argument("--client")
    p.add_argument("--today", type=dt.date.fromisoformat, default=dt.date.today())
    a = p.parse_args()
    build(a.client) if a.command == "build" else remind(a.today)
