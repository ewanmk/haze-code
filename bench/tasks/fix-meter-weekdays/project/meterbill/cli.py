"""Command line entry point."""
import argparse
import sys
from datetime import date

from . import format as fmt
from . import ingest, invoicing, reconcile
from .config import load_config
from .reports import monthly, statements, weekly
from .storage import Store


def build_parser():
    parser = argparse.ArgumentParser(prog="meterbill")
    parser.add_argument("--data", default="data", help="data directory")
    sub = parser.add_subparsers(dest="command", required=True)

    load = sub.add_parser("import", help="import a usage CSV")
    load.add_argument("file")

    week = sub.add_parser("weekly", help="weekly usage of one member")
    week.add_argument("customer")
    week.add_argument("day", type=date.fromisoformat)

    month = sub.add_parser("monthly", help="overview of all members")
    month.add_argument("period")

    bill = sub.add_parser("invoice", help="create the invoice of one month")
    bill.add_argument("customer")
    bill.add_argument("period")

    match = sub.add_parser("reconcile", help="match a bank CSV against the invoices")
    match.add_argument("file")

    state = sub.add_parser("statement", help="account statement")
    state.add_argument("customer")
    state.add_argument("--bank", help="bank CSV to apply first")
    return parser


def run(argv, out=sys.stdout):
    args = build_parser().parse_args(argv)
    store = Store(args.data)
    config = load_config(args.data)

    if args.command == "import":
        added, problems = ingest.import_file(store, args.file)
        for problem in problems:
            print("warning:", problem, file=sys.stderr)
        print(f"{added} events imported", file=out)
    elif args.command == "weekly":
        print(weekly.render(store, config, args.customer, args.day), file=out)
    elif args.command == "monthly":
        print(monthly.render(store, config, args.period), file=out)
    elif args.command == "invoice":
        invoice = invoicing.create_invoice(store, config, args.customer, args.period)
        print(f"{invoice.number}  {fmt.money(invoice.total, config.currency)}  due {invoice.due}", file=out)
    elif args.command == "reconcile":
        result = reconcile.match_payments(store.invoices(), reconcile.load_payments(args.file))
        for payment_id, number, applied in result.matches:
            print(f"{payment_id} -> {number}  {fmt.money(applied, config.currency)}", file=out)
        print(f"unmatched: {', '.join(result.unmatched) or 'none'}", file=out)
        print(f"open invoices: {len(result.open_amounts)}", file=out)
    else:
        payments = reconcile.load_payments(args.bank) if args.bank else []
        print(statements.statement(store, config, args.customer, payments), file=out)
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
