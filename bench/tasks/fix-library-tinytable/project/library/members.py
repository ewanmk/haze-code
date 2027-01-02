"""Membership."""
from .db import require
from .errors import LibraryError

TIERS = {
    "standard": {"limit": 3, "daily_fine": 25},
    "junior": {"limit": 2, "daily_fine": 10},
    "patron": {"limit": 6, "daily_fine": 25},
}


def add_member(database, name, email, tier="standard"):
    if tier not in TIERS:
        raise LibraryError(f"unknown tier: {tier}")
    members = database.table("members")
    address = email.strip().lower()
    if members.count({"email": address}):
        raise LibraryError(f"{address} is already registered")
    return members.insert({"name": name.strip(), "email": address, "tier": tier, "owes": 0})


def get_member(database, member_id):
    return require(database, "members", member_id)


def charge(database, member_id, cents):
    member = get_member(database, member_id)
    database.table("members").update(member_id, {"owes": member["owes"] + cents})


def pay(database, member_id, cents):
    member = get_member(database, member_id)
    if cents <= 0 or cents > member["owes"]:
        raise LibraryError("payment must be between 0 and the amount owed")
    database.table("members").update(member_id, {"owes": member["owes"] - cents})
    return member["owes"] - cents
