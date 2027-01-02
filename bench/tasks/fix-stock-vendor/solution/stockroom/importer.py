"""Book delivery CSV files. See docs/delivery-files.md."""
import csv
from dataclasses import dataclass, field

from .models import Movement, clean_code, line_key

COLUMNS = ("note", "line", "sku", "qty", "date")


@dataclass
class ImportResult:
    booked: int = 0
    skipped: int = 0
    warnings: list = field(default_factory=list)


def read_delivery(path):
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError("missing columns: " + ", ".join(missing))
        return list(reader)


def to_movement(row, catalogue, vendor_id):
    product = catalogue.product(row["sku"])
    vendor = catalogue.vendor(row.get("vendor") or row.get("supp" "lier") or vendor_id or product.vendor_id)
    quantity = int(row["qty"])
    if quantity <= 0:
        raise ValueError("quantity must be positive")
    return Movement(
        sku=product.sku,
        quantity=quantity,
        date=row["date"].strip(),
        kind="delivery",
        key=line_key(row["note"], row["line"]),
        vendor_id=vendor.id,
    )


def import_delivery(path, catalogue, ledger, orders, vendor_id=""):
    result = ImportResult()
    for number, row in enumerate(read_delivery(path), start=2):
        try:
            movement = to_movement(row, catalogue, vendor_id)
        except (KeyError, ValueError) as error:
            result.warnings.append(f"line {number}: {error}")
            continue
        if not ledger.record(movement):
            result.skipped += 1
            continue
        result.booked += 1
        po = clean_code(row.get("po") or "")
        if po:
            warning = orders.receive(po, movement.sku, movement.quantity)
            if warning:
                result.warnings.append(f"line {number}: {warning}")
    ledger.save()
    orders.save()
    return result
