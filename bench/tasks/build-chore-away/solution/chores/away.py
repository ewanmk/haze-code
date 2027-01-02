import datetime

from . import dates, members
from .errors import ChoreError


def add(data, name, first, last):
    member = members.find(data, name)
    a, b = dates.parse(first), dates.parse(last)
    if b < a:
        raise ChoreError("the end is before the start")
    entry = {"name": member, "from": a.isoformat(), "to": b.isoformat()}
    if entry not in data["away"]:
        data["away"].append(entry)


def is_away(data, member, week):
    end = week + datetime.timedelta(days=6)
    return any(a["name"] == member and a["from"] <= end.isoformat() and a["to"] >= week.isoformat()
               for a in data.get("away", []))


def listing(data):
    rows = sorted(data["away"], key=lambda a: (a["from"], a["name"]))
    return "\n".join(f"{a['name']}: {a['from']} to {a['to']}" for a in rows) or "Nobody is away."
