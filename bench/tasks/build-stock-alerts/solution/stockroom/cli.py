import argparse
import sys
from pathlib import Path

from . import commands, config
from .errors import StockError
from .store import Store


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="stockroom", description="Keep track of what is on the shelf.")
    sub = parser.add_subparsers(dest="command", required=True)

    def command(name, func, help_text, *names):
        p = sub.add_parser(name, help=help_text, description=help_text)
        for arg in names:
            p.add_argument(arg)
        p.set_defaults(func=func)
        return p

    add = command("add", commands.add, "add a new item", "sku", "name", "quantity")
    add.add_argument("--location", help="shelf or drawer")
    add.add_argument("--reorder", default="0", help="warn at or below this quantity")
    command("set-reorder", commands.set_reorder, "change a reorder level", "sku", "level")
    command("low", commands.low, "show what needs reordering")
    command("take", commands.take, "take some out of stock", "sku", "count")
    command("restock", commands.restock, "put more into stock", "sku", "count")
    command("remove", commands.remove, "delete an item", "sku")
    listing = command("list", commands.list_items, "show what is in stock")
    listing.add_argument("--location", help="only this location")
    command("export", commands.export, "write a CSV file", "file")
    command("import", commands.import_items, "read a CSV file", "file")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    folder = Path.cwd()
    try:
        args.func(args, Store(folder), config.load(folder))
    except StockError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0
