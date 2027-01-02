import argparse
import csv
import datetime
import json
import os
import re
import sys
from pathlib import Path


class Bad(Exception):
    pass


def path():
    return Path(os.environ.get("SPEND_FILE") or "spend.json")


def load():
    p = path()
    if not p.exists():
        return {"next": 1, "items": []}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        data["next"], data["items"]
    except (ValueError, KeyError, TypeError):
        raise Bad(f"{p} is corrupted")
    return data


def cents(text):
    if not re.fullmatch(r"\d+(\.\d{1,2})?|\.\d{1,2}", text):
        raise Bad("bad amount")
    whole, _, frac = text.partition(".")
    value = int(whole or 0) * 100 + int(frac.ljust(2, "0") or 0)
    if value <= 0:
        raise Bad("amount must be positive")
    return value


def money(c):
    return f"{c // 100}.{c % 100:02d}"


def day(text):
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", text):
        raise Bad("bad date")
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        raise Bad("bad date")
    return text


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("amount")
    a.add_argument("category")
    a.add_argument("--note", default="")
    a.add_argument("--date")
    ls = sub.add_parser("list")
    ls.add_argument("--month")
    ls.add_argument("--category")
    sub.add_parser("remove").add_argument("id", type=int)
    sub.add_parser("summary").add_argument("--month")
    sub.add_parser("export").add_argument("path")
    args = ap.parse_args()
    data = load()
    items = sorted(data["items"], key=lambda e: (e["date"], e["id"]))
    if getattr(args, "month", None):
        items = [e for e in items if e["date"].startswith(args.month + "-")]
    if args.cmd == "add":
        entry = {"id": data["next"], "cents": cents(args.amount), "category": args.category.lower(), "note": args.note,
                 "date": day(args.date) if args.date else datetime.date.today().isoformat()}
        data["items"].append(entry)
        data["next"] += 1
        path().write_text(json.dumps(data), encoding="utf-8")
        print(entry["id"])
    elif args.cmd == "remove":
        keep = [e for e in data["items"] if e["id"] != args.id]
        if len(keep) == len(data["items"]):
            raise Bad("no such id")
        data["items"] = keep
        path().write_text(json.dumps(data), encoding="utf-8")
    elif args.cmd == "list":
        for e in items:
            if not args.category or e["category"] == args.category.lower():
                print(e["id"], e["date"], e["category"], money(e["cents"]), e["note"])
    elif args.cmd == "summary":
        totals = {}
        for e in items:
            totals[e["category"]] = totals.get(e["category"], 0) + e["cents"]
        for name, c in sorted(totals.items(), key=lambda kv: (-kv[1], kv[0])):
            print(f"{name}: {money(c)}")
        print(f"total: {money(sum(totals.values()))}")
    else:
        with open(args.path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["id", "date", "category", "amount", "note"])
            for e in items:
                w.writerow([e["id"], e["date"], e["category"], money(e["cents"]), e["note"]])


if __name__ == "__main__":
    try:
        main()
    except Bad as e:
        sys.exit(f"error: {e}")
