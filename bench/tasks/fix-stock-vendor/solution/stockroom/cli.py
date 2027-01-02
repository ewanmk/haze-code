"""Command line interface."""
import argparse
import sys
from datetime import date

from . import importer, reports, vendors
from .catalogue import Catalogue, UnknownCode
from .config import load_config
from .ledger import Ledger
from .models import Movement
from .orders import OrderBook
from .storage import Store


def build_parser():
    parser = argparse.ArgumentParser(prog="stockroom")
    parser.add_argument("--data", default="data")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("products", help="list products with stock on hand")
    sub.add_parser("vendors", help="list vendors")

    order = sub.add_parser("order", help="create a purchase order")
    order.add_argument("vendor", help="vendor id")
    order.add_argument("items", nargs="+", metavar="SKU=QTY")

    deliver = sub.add_parser("import-delivery", help="book a delivery CSV")
    deliver.add_argument("file")
    deliver.add_argument("--vendor", default="", help="vendor id for rows without one")

    adjust = sub.add_parser("adjust", help="correct the stock of one product")
    adjust.add_argument("sku")
    adjust.add_argument("quantity", type=int)
    adjust.add_argument("--reason", default="count")

    report = sub.add_parser("report", help="valuation, low-stock or on-order")
    report.add_argument("name", choices=["valuation", "low-stock", "on-order"])
    report.add_argument("--vendor", default="", help="only this vendor (low-stock)")
    return parser


def parse_items(items):
    quantities = {}
    for item in items:
        sku, separator, quantity = item.partition("=")
        if not separator:
            raise ValueError(f"expected SKU=QTY, got {item!r}")
        quantities[sku] = int(quantity)
    return quantities


def run(argv, out=sys.stdout):
    args = build_parser().parse_args(argv)
    store = Store(args.data)
    config = load_config(args.data)
    catalogue = Catalogue.load(store)
    ledger = Ledger(store)
    orders = OrderBook(store)
    try:
        if args.command == "products":
            on_hand = ledger.on_hand()
            for p in catalogue.sorted_products():
                print(f"{p.sku:<10} {p.name:<32} {on_hand[p.sku]:>6}", file=out)
        elif args.command == "vendors":
            for s in vendors.ordered_for_report(catalogue.vendors, config):
                print(vendors.describe(s, config), file=out)
        elif args.command == "order":
            order = orders.create(catalogue, args.vendor, parse_items(args.items), date.today().isoformat())
            orders.save()
            print(f"created {order.number}", file=out)
        elif args.command == "import-delivery":
            result = importer.import_delivery(args.file, catalogue, ledger, orders, args.vendor)
            for warning in result.warnings:
                print("warning:", warning, file=sys.stderr)
            print(f"booked {result.booked}, already booked {result.skipped}", file=out)
        elif args.command == "adjust":
            product = catalogue.product(args.sku)
            ledger.record(Movement(product.sku, args.quantity, date.today().isoformat(), "adjust", reason=args.reason))
            ledger.save()
            print(f"{product.sku} now {ledger.on_hand()[product.sku]}", file=out)
        elif args.name == "valuation":
            print(reports.valuation(catalogue, ledger, config), file=out)
        elif args.name == "low-stock":
            print(reports.low_stock(catalogue, ledger, orders, config, args.vendor), file=out)
        else:
            print(reports.on_order(catalogue, orders), file=out)
    except (UnknownCode, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
