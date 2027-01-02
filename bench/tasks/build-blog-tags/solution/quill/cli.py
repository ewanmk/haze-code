import argparse
import sys
from pathlib import Path

from .build import build
from .errors import SiteError
from .scaffold import new_post


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="quill")
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="generate the site")
    b.add_argument("site")
    b.add_argument("--out", help="output folder (default: SITE/public)")
    b.add_argument("--drafts", action="store_true", help="include draft posts")
    n = sub.add_parser("new", help="start a new post")
    n.add_argument("site")
    n.add_argument("title")
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            out = Path(args.out) if args.out else Path(args.site) / "public"
            count = build(Path(args.site), out, args.drafts)
            print(f"built {count} posts into {out}")
        else:
            print(new_post(Path(args.site), args.title))
    except SiteError as e:
        print(f"quill: {e}", file=sys.stderr)
        return 1
    return 0
