"""Time helpers. Aware datetimes only leave this module."""
import re
from datetime import date, datetime, timedelta, timezone

_OFFSET = re.compile(r"^([+-])(\d{2}):?(\d{2})$")


def parse_offset(text):
    """'-05:30' -> a timezone object."""
    match = _OFFSET.match(text.strip())
    if not match:
        raise ValueError(f"bad utc offset: {text!r}")
    sign, hours, minutes = match.groups()
    delta = timedelta(hours=int(hours), minutes=int(minutes))
    return timezone(-delta if sign == "-" else delta)


def as_utc(moment, assume=timezone.utc):
    """Convert to UTC; naive values are read as being in `assume`."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=assume)
    wall = moment.replace(tzinfo=None)
    return (wall + moment.utcoffset()).replace(tzinfo=timezone.utc)


def parse_stored(text):
    """Read a timestamp as we write it ourselves (UTC, trailing Z)."""
    return as_utc(datetime.fromisoformat(text.replace("Z", "+00:00")))


def local_day(moment, utc_offset):
    return moment.astimezone(parse_offset(utc_offset)).date()


def week_start(day, first_weekday=0):
    return day - timedelta(days=(day.weekday() - first_weekday) % 7)


def week_days(day, first_weekday=0):
    start = week_start(day, first_weekday)
    return [start + timedelta(days=i) for i in range(7)]


def month_of(day):
    return f"{day.year:04d}-{day.month:02d}"


def month_end(period):
    year, month = (int(part) for part in period.split("-"))
    following = date(year + (month == 12), month % 12 + 1, 1)
    return following - timedelta(days=1)
