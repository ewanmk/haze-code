import csv
from pathlib import Path

from .errors import StockError
from .models import Item, parse_count

COLUMNS = ["sku", "name", "quantity", "location", "reorder"]


def export(items: list[Item], path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, COLUMNS)
        writer.writeheader()
        writer.writerows(i.to_dict() for i in items)


def read(path: Path) -> list[Item]:
    if not path.exists():
        raise StockError(f"no such file: {path}")
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    items = []
    for row in rows:
        if not row.get("sku"):
            raise StockError("every row needs a sku")
        items.append(Item(row["sku"].upper(), row.get("name") or "", parse_count(row.get("quantity") or "0"),
                          row.get("location") or "", parse_count(row.get("reorder") or "0", "reorder level")))
    return items
