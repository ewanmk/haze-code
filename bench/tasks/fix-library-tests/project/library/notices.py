"""Lists and letters for the front desk."""
from .db import day


def overdue(database, today):
    """Open loans past their due date, longest overdue first."""
    late = database.table("loans").find(
        lambda l: l["returned"] is None and day(l["due"]) < today, order_by="due")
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
    for hold in database.table("holds").find({"status": "ready"}, order_by="until"):
        member = database.table("members").get(hold["member_id"])
        book = database.table("books").get(hold["book_id"])
        notices.append(f"{member['email']}: '{book['title']}' is waiting for you until {hold['until']}.")
    return notices


def history(database, member_id, limit=5):
    """The latest loans of a member, newest first."""
    loans = database.table("loans").find({"member_id": member_id}, order_by="-out", limit=limit)
    result = []
    for loan in loans:
        book = database.table("books").get(loan["book_id"])
        title = book["title"] if book else "(withdrawn)"
        result.append((loan["out"], title, loan["returned"]))
    return result
