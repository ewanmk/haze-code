import sys
from pathlib import Path

from . import csvio
from .errors import StockError
from .formatting import table
from .models import Item, parse_count
from .store import Store


def add(args, store: Store, settings: dict) -> None:
    sku = args.sku.upper()
    if sku in store.items:
        raise StockError(f"{sku} already exists")
    location = args.location if args.location is not None else settings["default_location"]
    store.items[sku] = Item(sku, args.name, parse_count(args.quantity), location,
                            parse_count(args.reorder, "reorder level"))
    store.save()
    print(f"added {sku}")


def take(args, store: Store, settings: dict) -> None:
    item = store.get(args.sku)
    count = parse_count(args.count, "count", 1)
    if count > item.quantity:
        raise StockError(f"only {item.quantity} of {item.sku} in stock")
    item.quantity -= count
    store.save()
    print(f"{item.sku}: {item.quantity} left")
    if item.low and settings["alerts"]:
        print(f"warning: {item.sku} is low (reorder level {item.reorder})", file=sys.stderr)


def restock(args, store: Store, settings: dict) -> None:
    item = store.get(args.sku)
    item.quantity += parse_count(args.count, "count", 1)
    store.save()
    print(f"{item.sku}: {item.quantity} now")


def remove(args, store: Store, settings: dict) -> None:
    item = store.get(args.sku)
    del store.items[item.sku]
    store.save()
    print(f"removed {item.sku}")


def list_items(args, store: Store, settings: dict) -> None:
    items = sorted(store.items.values(), key=lambda i: i.sku)
    if args.location:
        items = [i for i in items if i.location == args.location]
    if not items:
        print("Nothing in stock.")
        return
    rows = [[i.sku, i.name, i.quantity, i.location, "LOW" if i.low and settings["alerts"] else ""] for i in items]
    print(table(["SKU", "NAME", "QTY", "LOCATION", ""], rows))


def set_reorder(args, store: Store, settings: dict) -> None:
    item = store.get(args.sku)
    item.reorder = parse_count(args.level, "reorder level")
    store.save()
    print(f"{item.sku}: reorder level {item.reorder}")


def low(args, store: Store, settings: dict) -> None:
    items = sorted((i for i in store.items.values() if i.low), key=lambda i: (i.quantity - i.reorder, i.sku))
    if not items:
        print("Nothing to reorder.")
        return
    print(table(["SKU", "NAME", "QTY", "LEVEL"], [[i.sku, i.name, i.quantity, i.reorder] for i in items]))


def export(args, store: Store, settings: dict) -> None:
    csvio.export(sorted(store.items.values(), key=lambda i: i.sku), Path(args.file))
    print(f"exported {len(store.items)} items")


def import_items(args, store: Store, settings: dict) -> None:
    items = csvio.read(Path(args.file))
    for item in items:
        store.items[item.sku] = item
    store.save()
    print(f"imported {len(items)} items")
