from . import dates
from .errors import ChoreError


def assignments(data: dict, week) -> list[tuple[str, str]]:
    """(task, member) pairs for the week starting on Monday `week`."""
    members = data["members"]
    if not members:
        raise ChoreError("add a member first")
    number = week.isocalendar().week
    return [(task, members[(number + i) % len(members)]) for i, task in enumerate(data["tasks"])]


def schedule(data: dict, start, count: int):
    for week in dates.weeks(start, count):
        yield week, assignments(data, week)
