import datetime

from .errors import ChoreError


def parse(text: str) -> datetime.date:
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        raise ChoreError(f"not a date: {text}") from None


def monday(day: datetime.date) -> datetime.date:
    return day - datetime.timedelta(days=day.weekday())


def weeks(start: datetime.date, count: int):
    first = monday(start)
    for i in range(count):
        yield first + datetime.timedelta(weeks=i)
