"""Price plans. Unit prices are in cents."""

PLANS = {
    "flex": {"base": 0, "day_pass": 1800, "room_minutes": 20, "print_pages": 8, "locker_day": 100, "free": {}},
    "resident": {
        "base": 14900, "day_pass": 900, "room_minutes": 15, "print_pages": 6, "locker_day": 0,
        "free": {"day_pass": 10, "room_minutes": 120, "print_pages": 100},
    },
    "team": {
        "base": 39900, "day_pass": 700, "room_minutes": 10, "print_pages": 5, "locker_day": 0,
        "free": {"day_pass": 40, "room_minutes": 600, "print_pages": 500},
    },
}

LABELS = {
    "day_pass": "Day passes",
    "room_minutes": "Meeting room minutes",
    "print_pages": "Printed pages",
    "locker_day": "Locker days",
}


def plan_for(name):
    try:
        return PLANS[name]
    except KeyError:
        raise ValueError(f"unknown plan: {name}") from None


def charge(plan_name, kind, quantity):
    """Cost of `quantity` units in one month, after the plan's free allowance."""
    plan = plan_for(plan_name)
    billable = max(0, quantity - plan["free"].get(kind, 0))
    return billable * plan[kind]


def tax_on(net, percent):
    """Tax rounded half up to a whole cent."""
    return (net * percent + 50) // 100
