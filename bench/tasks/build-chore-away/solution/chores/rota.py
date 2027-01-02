from . import away, dates
from .errors import ChoreError


def assignments(data: dict, week) -> list[tuple[str, str]]:
    """(task, member) pairs for the week starting on Monday `week`."""
    members = data["members"]
    if not members:
        raise ChoreError("add a member first")
    number = week.isocalendar().week
    def pick(i):
        for step in range(len(members)):
            member = members[(number + i + step) % len(members)]
            if not away.is_away(data, member, week):
                return member
        return "nobody"

    return [(task, pick(i)) for i, task in enumerate(data["tasks"])]


def schedule(data: dict, start, count: int):
    for week in dates.weeks(start, count):
        yield week, assignments(data, week)
