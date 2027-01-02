import argparse
import datetime
import sys
from pathlib import Path

from . import away, dates, members, render, rota, stats, store
from .errors import ChoreError


def build_parser():
    parser = argparse.ArgumentParser(prog="chores", description="The flat's chore rota.")
    sub = parser.add_subparsers(dest="command", required=True)
    m = sub.add_parser("member", help="add or remove flatmates")
    m.add_argument("action", choices=["add", "remove"])
    m.add_argument("name")
    t = sub.add_parser("task", help="add a task")
    t.add_argument("action", choices=["add"])
    t.add_argument("name")
    a = sub.add_parser("away", help="record that someone is away")
    a.add_argument("name", nargs="?")
    a.add_argument("first", nargs="?")
    a.add_argument("last", nargs="?")
    for name, help_text in (("show", "print the rota"), ("stats", "turns per person"), ("ics", "calendar file")):
        p = sub.add_parser(name, help=help_text)
        if name == "ics":
            p.add_argument("file")
        p.add_argument("--from", dest="start")
        p.add_argument("--weeks", type=int, default=4)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        data = store.load()
        if args.command == "member":
            if args.action == "add":
                members.add(data, args.name)
            else:
                members.remove(data, args.name)
            store.save(data)
        elif args.command == "away":
            if args.name is None:
                print(away.listing(data))
            elif args.first is None or args.last is None:
                raise ChoreError("give a name, a first day and a last day")
            else:
                away.add(data, args.name, args.first, args.last)
                store.save(data)
        elif args.command == "task":
            data["tasks"].append(args.name)
            store.save(data)
        else:
            start = dates.parse(args.start) if args.start else datetime.date.today()
            plan = list(rota.schedule(data, start, args.weeks))
            if args.command == "show":
                print(render.text(plan))
            elif args.command == "stats":
                print(stats.counts(data, plan))
            else:
                Path(args.file).write_text(render.ics(plan), encoding="utf-8", newline="")
    except ChoreError as e:
        print(f"chores: {e}", file=sys.stderr)
        return 1
    return 0
