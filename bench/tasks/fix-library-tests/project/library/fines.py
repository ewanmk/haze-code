"""Late fees, in cents."""
from . import calendar
from .members import TIERS

GRACE_DAYS = 2
CAP = 10000


def fine_for(due, returned, tier):
    if returned <= due:
        return 0
    if (returned - due).days <= GRACE_DAYS:
        return 0
    chargeable = calendar.open_days_between(due, returned) - GRACE_DAYS
    return min(chargeable * TIERS[tier]["daily_fine"], CAP)
