"""Import usage CSV exports: event_id,customer_id,kind,quantity,timestamp."""
import csv
from datetime import datetime

from . import timeutil
from .models import EVENT_KINDS, Event

REQUIRED = ("event_id", "customer_id", "kind", "quantity", "timestamp")


class ImportProblem(ValueError):
    pass


def parse_timestamp(raw, utc_offset):
    """Turn one reader timestamp into an aware UTC datetime."""
    text = raw.strip().replace(" ", "T", 1)
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    return timeutil.as_utc(moment, assume=timeutil.parse_offset(utc_offset))


def parse_quantity(raw, line_number):
    try:
        value = int(raw.strip())
    except ValueError:
        raise ImportProblem(f"line {line_number}: quantity {raw!r} is not a whole number") from None
    if value <= 0:
        raise ImportProblem(f"line {line_number}: quantity must be positive")
    return value


def read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = [c for c in REQUIRED if c not in (reader.fieldnames or [])]
        if missing:
            raise ImportProblem("missing columns: " + ", ".join(missing))
        yield from enumerate(reader, start=2)


def load_events(path, customers):
    events, problems = [], []
    for line_number, row in read_rows(path):
        customer = customers.get(row["customer_id"].strip())
        if customer is None:
            problems.append(f"line {line_number}: unknown customer {row['customer_id']!r}")
            continue
        kind = row["kind"].strip().lower()
        if kind not in EVENT_KINDS:
            problems.append(f"line {line_number}: unknown kind {kind!r}")
            continue
        try:
            quantity = parse_quantity(row["quantity"], line_number)
            at = parse_timestamp(row["timestamp"], customer.utc_offset)
        except ValueError as error:
            problems.append(str(error))
            continue
        events.append(Event(row["event_id"].strip(), customer.id, kind, quantity, at))
    return events, problems


def import_file(store, path):
    events, problems = load_events(path, store.customers())
    return store.add_events(events), problems
