from datetime import datetime

from . import report, store, timeutil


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
    print(report.render(store.load(), settings, args.month))
