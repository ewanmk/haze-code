import json
from pathlib import Path

from .errors import StockError
from .models import Item

SCHEMA_VERSION = 2

# version -> function that upgrades a whole data dict from that version to the next
def _add_reorder(data):
    for row in data["items"]:
        row.setdefault("reorder", 0)
    return data


MIGRATIONS = {1: _add_reorder}


class Store:
    def __init__(self, folder: Path):
        self.path = folder / "stock.json"
        self.items: dict[str, Item] = {}
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            while data["version"] < SCHEMA_VERSION:
                data = MIGRATIONS[data["version"]](data)
                data["version"] += 1
            self.items = {row["sku"]: Item.from_dict(row) for row in data["items"]}

    def get(self, sku: str) -> Item:
        try:
            return self.items[sku.upper()]
        except KeyError:
            raise StockError(f"no item {sku.upper()}") from None

    def save(self) -> None:
        data = {"version": SCHEMA_VERSION, "items": [i.to_dict() for i in self.items.values()]}
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")
