import argparse
import sys

from . import commands, store
from .settings import Settings


def build_parser():
    parser = argparse.ArgumentParser(prog="punch", description="Track billable time.")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("start", help="start a timer")
    p.add_argument("project")
    p.add_argument("--note", default="")
    p.set_defaults(func=commands.start)
    sub.add_parser("stop", help="stop the timer").set_defaults(func=commands.stop)
    p = sub.add_parser("log", help="add a finished entry")
    p.add_argument("project")
    p.add_argument("begin")
    p.add_argument("end")
    p.add_argument("--note", default="")
    p.set_defaults(func=commands.log)
    sub.add_parser("status", help="what is running").set_defaults(func=commands.status)
    p = sub.add_parser("report", help="time per project")
    p.add_argument("--month")
    p.set_defaults(func=commands.show_report)
    p = sub.add_parser("rate", help="set the hourly rate of a project")
    p.add_argument("project")
    p.add_argument("amount")
    p.set_defaults(func=commands.set_rate)
    p = sub.add_parser("invoice", help="bill a project for a month")
    p.add_argument("project")
    p.add_argument("--month", required=True)
    p.set_defaults(func=commands.show_invoice)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        args.func(args, Settings(store.data_path().resolve().parent))
    except commands.PunchError as e:
        print(f"punch: {e}", file=sys.stderr)
        return 1
    return 0
