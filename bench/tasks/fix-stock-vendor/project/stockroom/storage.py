"""JSON persistence in a data directory."""
import json
from pathlib import Path

from .models import Movement, Product, PurchaseOrder, Supplier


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
        data = self.read("catalogue", {"suppliers": [], "products": []})
        suppliers = {row["id"]: Supplier(**row) for row in data["suppliers"]}
        products = {row["sku"]: Product(**row) for row in data["products"]}
        return suppliers, products

    def load_movements(self):
        return [Movement(**row) for row in self.read("movements", [])]

    def save_movements(self, movements):
        self.write("movements", [m.to_dict() for m in movements])

    def load_orders(self):
        return [PurchaseOrder.from_dict(row) for row in self.read("orders", [])]

    def save_orders(self, orders):
        self.write("orders", [o.to_dict() for o in orders])
