"""Numbers for the yearly report."""
from collections import Counter


def popular(database, year, limit=3):
    """(title, loans) of the most borrowed books of a year, ties by title."""
    loans = database.table("loans").find(lambda l: l["out"].startswith(f"{year}-"))
    counts = Counter(loan["book_id"] for loan in loans)
    rows = []
    for book_id, number in counts.items():
        book = database.table("books").get(book_id)
        if book is not None:
            rows.append((book["title"], number))
    rows.sort(key=lambda row: (-row[1], row[0]))
    return rows[:limit]


def totals(database):
    return {
        "books": database.table("books").count(),
        "copies": sum(b["copies"] for b in database.table("books").find()),
        "members": database.table("members").count(),
        "on_loan": database.table("loans").count({"returned": None}),
        "owed": sum(m["owes"] for m in database.table("members").find()),
    }
