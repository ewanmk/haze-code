"""Lending, returning and renewing."""
from datetime import timedelta

from . import calendar, fines, holds
from .books import available_copies, get_book
from .db import day, require
from .errors import LibraryError
from .members import TIERS, charge, get_member

LOAN_DAYS = 21
MAX_RENEWALS = 2
BLOCK_AT = 500


def due_date(start):
    return calendar.next_open(start + timedelta(days=LOAN_DAYS))


def open_loans(database, member_id):
    return database.table("loans").find({"member_id": member_id, "returned": None}, order_by="due")


def lend(database, book_id, member_id, today):
    get_book(database, book_id)
    member = get_member(database, member_id)
    if member["owes"] >= BLOCK_AT:
        raise LibraryError("please pay your fines first")
    if len(open_loans(database, member_id)) >= TIERS[member["tier"]]["limit"]:
        raise LibraryError("loan limit reached")
    if database.table("loans").count({"book_id": book_id, "member_id": member_id, "returned": None}):
        raise LibraryError("you already have this book")
    ready = database.table("holds").find({"book_id": book_id, "member_id": member_id, "status": "ready"})
    if not ready and available_copies(database, book_id) <= 0:
        raise LibraryError("no copy available")
    for hold in database.table("holds").find(
            lambda h: h["book_id"] == book_id and h["member_id"] == member_id and h["status"] in ("waiting", "ready")):
        database.table("holds").update(hold["id"], {"status": "collected"})
    return database.table("loans").insert({
        "book_id": book_id,
        "member_id": member_id,
        "out": today.isoformat(),
        "due": due_date(today).isoformat(),
        "returned": None,
        "renewals": 0,
    })


def give_back(database, loan_id, today):
    """Close a loan. Returns the fine in cents."""
    loan = require(database, "loans", loan_id)
    if loan["returned"] is not None:
        raise LibraryError("this loan is already closed")
    member = get_member(database, loan["member_id"])
    fine = fines.fine_for(day(loan["due"]), today, member["tier"])
    database.table("loans").update(loan_id, {"returned": today.isoformat()})
    if fine:
        charge(database, member["id"], fine)
    holds.promote(database, loan["book_id"], today)
    return fine


def renew(database, loan_id, today):
    loan = require(database, "loans", loan_id)
    if loan["returned"] is not None:
        raise LibraryError("this loan is already closed")
    if loan["renewals"] >= MAX_RENEWALS:
        raise LibraryError("no renewals left")
    if any(h["member_id"] != loan["member_id"] for h in holds.active_holds(database, loan["book_id"])):
        raise LibraryError("somebody else is waiting for this book")
    new_due = due_date(today).isoformat()
    database.table("loans").update(loan_id, {"due": new_due, "renewals": loan["renewals"] + 1})
    return new_due
