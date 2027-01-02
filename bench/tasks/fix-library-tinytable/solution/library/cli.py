"""Command line front end."""
import argparse
import sys
from datetime import date

from . import books, holds, loans, members, notices, search, stats
from .db import open_database
from .errors import LibraryError


def build_parser():
    parser = argparse.ArgumentParser(prog="library")
    parser.add_argument("--db", default="library.json")
    parser.add_argument("--today", type=date.fromisoformat, default=None)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("add-book")
    p.add_argument("isbn")
    p.add_argument("title")
    p.add_argument("author")
    p.add_argument("--copies", type=int, default=1)
    p = sub.add_parser("add-member")
    p.add_argument("name")
    p.add_argument("email")
    p.add_argument("--tier", default="standard")
    for name, args in (("lend", ("book", "member")), ("hold", ("book", "member")), ("return", ("loan",)),
                       ("renew", ("loan",)), ("cancel-hold", ("hold",)), ("history", ("member",))):
        p = sub.add_parser(name)
        for arg in args:
            p.add_argument(arg, type=int)
    p = sub.add_parser("pay")
    p.add_argument("member", type=int)
    p.add_argument("cents", type=int)
    p = sub.add_parser("search")
    p.add_argument("query")
    for name in ("overdue", "notices", "expire", "totals"):
        sub.add_parser(name)
    return parser


def run(argv, out=sys.stdout):
    args = build_parser().parse_args(argv)
    db = open_database(args.db)
    today = args.today or date.today()
    command = args.command
    try:
        if command == "add-book":
            print(f"book {books.add_book(db, args.isbn, args.title, args.author, args.copies)}", file=out)
        elif command == "add-member":
            print(f"member {members.add_member(db, args.name, args.email, args.tier)}", file=out)
        elif command == "lend":
            print(f"loan {loans.lend(db, args.book, args.member, today)}", file=out)
        elif command == "return":
            fine = loans.give_back(db, args.loan, today)
            print(f"returned, fine {fine / 100:.2f}", file=out)
        elif command == "renew":
            print(f"due {loans.renew(db, args.loan, today)}", file=out)
        elif command == "hold":
            print(f"hold {holds.place_hold(db, args.book, args.member, today)}", file=out)
        elif command == "cancel-hold":
            holds.cancel_hold(db, args.hold, today)
            print("cancelled", file=out)
        elif command == "pay":
            print(f"still owes {members.pay(db, args.member, args.cents) / 100:.2f}", file=out)
        elif command == "history":
            for out_date, title, returned in notices.history(db, args.member):
                print(f"{out_date}  {title}  {returned or 'on loan'}", file=out)
        elif command == "search":
            for book in search.search(db, args.query):
                print(f"{book['id']}  {book['title']} by {book['author']}", file=out)
        elif command == "overdue":
            for row in notices.overdue(db, today):
                print(f"{row['member']}: {row['title']}, {row['days']} days", file=out)
        elif command == "notices":
            for line in notices.pickup_notices(db):
                print(line, file=out)
        elif command == "expire":
            print(f"{holds.expire(db, today)} holds expired", file=out)
        else:
            for key, value in stats.totals(db).items():
                print(f"{key}: {value}", file=out)
    except LibraryError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    db.commit()
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
