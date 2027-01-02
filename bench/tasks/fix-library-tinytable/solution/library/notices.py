"""Lists and letters for the front desk."""
from .db import day


def overdue(database, today):
    """Open loans past their due date, longest overdue first."""
    late = database.table("loans").select(
        lambda l: l["returned"] is None and day(l["due"]) < today, sort="due")
    rows = []
    for loan in late:
        member = database.table("members").get(loan["member_id"])
        book = database.table("books").get(loan["book_id"])
        rows.append({
            "loan": loan["id"],
            "member": member["name"],
            "title": book["title"],
            "due": loan["due"],
            "days": (today - day(loan["due"])).days,
        })
    return rows


def pickup_notices(database):
    notices = []
    for hold in database.table("holds").select(status="ready", sort="until"):
        member = database.table("members").get(hold["member_id"])
        book = database.table("books").get(hold["book_id"])
        notices.append(f"{member['email']}: '{book['title']}' is waiting for you until {hold['until']}.")
    return notices


def history(database, member_id, limit=5):
    """The latest loans of a member, newest first."""
    loans = database.table("loans").select(member_id=member_id, sort="out", reverse=True, limit=limit)
    result = []
    for loan in loans:
        books = list(database.table("books").select(id=loan["book_id"]))
        title = books[0]["title"] if books else "(withdrawn)"
        result.append((loan["out"], title, loan["returned"]))
    return result
