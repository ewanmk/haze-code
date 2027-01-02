import sys
from datetime import datetime
from decimal import Decimal, InvalidOperation

from . import invoice, report, store, timeutil


class PunchError(Exception):
    pass


def start(args, settings):
    entries = store.load()
    if store.running(entries):
        raise PunchError("a timer is already running")
    entries.append({"project": args.project, "start": timeutil.stamp(datetime.now()), "end": None, "note": args.note})
    store.save(entries)
    print(f"started {args.project}")


def stop(args, settings):
    entries = store.load()
    entry = store.running(entries)
    if not entry:
        raise PunchError("no timer running")
    entry["end"] = timeutil.stamp(datetime.now())
    store.save(entries)
    print(f"stopped {entry['project']} after {timeutil.hhmm(timeutil.minutes(entry))}")


def log(args, settings):
    try:
        begin, end = timeutil.parse(args.begin), timeutil.parse(args.end)
    except ValueError:
        raise PunchError('times look like "2026-03-02 09:00"') from None
    if end <= begin:
        raise PunchError("end must be after start")
    entries = store.load()
    entries.append({"project": args.project, "start": timeutil.stamp(begin), "end": timeutil.stamp(end), "note": args.note})
    store.save(entries)
    print("logged")


def status(args, settings):
    entry = store.running(store.load())
    print(f"{entry['project']} since {entry['start']}" if entry else "idle")


def show_report(args, settings):
    print(report.render(store.load(), settings, args.month, store.rates()))


def set_rate(args, settings):
    try:
        value = Decimal(args.amount)
        if not value.is_finite() or value <= 0:
            raise InvalidOperation
    except InvalidOperation:
        raise PunchError("rate must be a positive number") from None
    store.set_rate(args.project, f"{value:.2f}")
    print(f"{args.project}: {value:.2f} {settings.currency}/h")


def show_invoice(args, settings):
    rate = store.rates().get(args.project)
    if rate is None:
        raise PunchError(f"no rate for {args.project}")
    entries = store.load()
    print(invoice.render(entries, rate, settings, args.project, args.month))
    timer = store.running(entries)
    if timer and timer["project"] == args.project:
        print("note: a running timer is not included", file=sys.stderr)
