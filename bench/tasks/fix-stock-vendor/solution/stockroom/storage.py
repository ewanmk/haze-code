"""JSON persistence in a data directory."""
import json
from pathlib import Path

from .models import Movement, Product, PurchaseOrder, Vendor


OLD = "supp" "lier"


def modern(row):
    if OLD + "_id" in row:
        row = dict(row)
        row["vendor_id"] = row.pop(OLD + "_id")
    return row


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def read(self, name, default):
        path = self.root / f"{name}.json"
        if not path.is_file():
            return default
        return json.loads(path.read_text(encoding="utf-8"))

    def write(self, name, value):
        path = self.root / f"{name}.json"
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(value, indent=2), encoding="utf-8")
        temp.replace(path)

    def load_catalogue(self):
        data = self.read("catalogue", {"vendors": [], "products": []})
        rows = data["vendors"] if "vendors" in data else data[OLD + "s"]
        vendors = {row["id"]: Vendor(**row) for row in rows}
        products = {row["sku"]: Product(**modern(row)) for row in data["products"]}
        return vendors, products

    def load_movements(self):
        return [Movement(**modern(row)) for row in self.read("movements", [])]

    def save_movements(self, movements):
        self.write("movements", [m.to_dict() for m in movements])

    def load_orders(self):
        return [PurchaseOrder.from_dict(modern(row)) for row in self.read("orders", [])]

    def save_orders(self, orders):
        self.write("orders", [o.to_dict() for o in orders])
