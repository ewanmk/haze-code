"""Group events by the member's local calendar."""
from collections import Counter

from . import timeutil
from .models import EVENT_KINDS


def by_day(events, customer):
    """{local date: Counter(kind -> quantity)}"""
    days = {}
    for event in events:
        day = timeutil.local_day(event.at, customer.utc_offset)
        days.setdefault(day, Counter())[event.kind] += event.quantity
    return days


def for_month(events, customer, period):
    totals = Counter({kind: 0 for kind in EVENT_KINDS})
    for day, counts in by_day(events, customer).items():
        if timeutil.month_of(day) == period:
            totals.update(counts)
    return totals


def for_days(events, customer, days):
    grouped = by_day(events, customer)
    return [(day, grouped.get(day, Counter())) for day in days]
