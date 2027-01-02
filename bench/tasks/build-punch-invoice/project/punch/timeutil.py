import math
from datetime import datetime

FORMAT = "%Y-%m-%d %H:%M"


def parse(text: str) -> datetime:
    return datetime.strptime(text, FORMAT)


def stamp(moment: datetime) -> str:
    return moment.strftime(FORMAT)


def minutes(entry: dict) -> int:
    return int((parse(entry["end"]) - parse(entry["start"])).total_seconds() // 60)


def rounded(mins: int, step: int) -> int:
    """Round a duration up to the billing step."""
    return mins if step <= 0 else math.ceil(mins / step) * step


def hhmm(mins: int) -> str:
    return f"{mins // 60}:{mins % 60:02d}"
