"""Opening days."""
from datetime import date, timedelta

CLOSED_WEEKDAYS = {6, 0}  # Sunday, Monday

HOLIDAYS = {
    (1, 1), (5, 1), (10, 3), (12, 24), (12, 25), (12, 26), (12, 31),
}


def is_open(day: date) -> bool:
    return day.weekday() not in CLOSED_WEEKDAYS and (day.month, day.day) not in HOLIDAYS


def next_open(day: date) -> date:
    """`day` itself if the library is open then, otherwise the next open day."""
    while not is_open(day):
        day += timedelta(days=1)
    return day


def open_days_between(start: date, end: date) -> int:
    """Open days after `start`, up to and including `end`."""
    count = 0
    current = start
    while current < end:
        current += timedelta(days=1)
        if is_open(current):
            count += 1
    return count
