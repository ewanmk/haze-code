"""The waiting list."""
from datetime import timedelta

from .books import available_copies, get_book
from .db import day, require
from .errors import LibraryError
from .members import get_member

PICKUP_DAYS = 7


def active_holds(database, book_id):
    """Waiting and ready holds of one book, first come first served."""
    holds = database.table("holds").find(
        lambda h: h["book_id"] == book_id and h["status"] in ("waiting", "ready"))
    return sorted(holds, key=lambda h: (h["placed"], h["id"]))


def place_hold(database, book_id, member_id, today):
    get_book(database, book_id)
    get_member(database, member_id)
    if any(h["member_id"] == member_id for h in active_holds(database, book_id)):
        raise LibraryError("already on the waiting list")
    if database.table("loans").count({"book_id": book_id, "member_id": member_id, "returned": None}):
        raise LibraryError("you have this book at the moment")
    if available_copies(database, book_id) > 0:
        raise LibraryError("a copy is on the shelf, just borrow it")
    return database.table("holds").insert(
        {"book_id": book_id, "member_id": member_id, "placed": today.isoformat(), "status": "waiting", "until": None})


def cancel_hold(database, hold_id, today):
    hold = require(database, "holds", hold_id)
    database.table("holds").update(hold_id, {"status": "cancelled"})
    if hold["status"] == "ready":
        promote(database, hold["book_id"], today)


def promote(database, book_id, today):
    """Give free copies to the next people in line. Returns the holds that became ready."""
    promoted = []
    for hold in active_holds(database, book_id):
        if available_copies(database, book_id) <= 0:
            break
        if hold["status"] != "waiting":
            continue
        until = (today + timedelta(days=PICKUP_DAYS)).isoformat()
        database.table("holds").update(hold["id"], {"status": "ready", "until": until})
        promoted.append(database.table("holds").get(hold["id"]))
    return promoted


def expire(database, today):
    """Drop ready holds nobody collected. Returns how many expired."""
    expired = database.table("holds").find(lambda h: h["status"] == "ready" and day(h["until"]) < today)
    for hold in expired:
        database.table("holds").update(hold["id"], {"status": "expired"})
        promote(database, hold["book_id"], today)
    return len(expired)
