"""JSON files in one data directory."""
import json
from pathlib import Path

from . import timeutil
from .models import Customer, Event, Invoice


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _read(self, name, default):
        path = self.root / name
        if not path.is_file():
            return default
        return json.loads(path.read_text(encoding="utf-8"))

    def _write(self, name, value):
        path = self.root / name
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(value, indent=2), encoding="utf-8")
        temp.replace(path)

    # customers
    def customers(self):
        return {row["id"]: Customer.from_dict(row) for row in self._read("customers.json", [])}

    def customer(self, customer_id):
        found = self.customers().get(customer_id)
        if found is None:
            raise KeyError(f"no such customer: {customer_id}")
        return found

    # events
    def events(self, customer_id=None):
        rows = self._read("events.json", [])
        events = [
            Event(row["id"], row["customer_id"], row["kind"], row["quantity"], timeutil.parse_stored(row["at"]))
            for row in rows
        ]
        if customer_id is not None:
            events = [e for e in events if e.customer_id == customer_id]
        return events

    def add_events(self, events):
        """Append events whose id is new. Returns how many were added."""
        rows = self._read("events.json", [])
        known = {row["id"] for row in rows}
        added = 0
        for event in events:
            if event.id in known:
                continue
            known.add(event.id)
            rows.append(event.to_dict())
            added += 1
        self._write("events.json", rows)
        return added

    # invoices
    def invoices(self):
        return [Invoice.from_dict(row) for row in self._read("invoices.json", [])]

    def save_invoice(self, invoice):
        rows = [r for r in self._read("invoices.json", []) if r["number"] != invoice.number]
        rows.append(invoice.to_dict())
        rows.sort(key=lambda r: r["number"])
        self._write("invoices.json", rows)

    def next_invoice_number(self):
        numbers = [int(i.number.split("-")[1]) for i in self.invoices()]
        return f"INV-{max(numbers, default=0) + 1:06d}"
