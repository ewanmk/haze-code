"""The catalogue."""
from . import isbn as isbn_rules
from .db import require
from .errors import LibraryError


def add_book(database, isbn, title, author, copies=1):
    if not isbn_rules.is_valid(isbn):
        raise LibraryError(f"not a valid ISBN: {isbn}")
    if copies < 1:
        raise LibraryError("a book needs at least one copy")
    code = isbn_rules.normalise(isbn)
    books = database.table("books")
    existing = books.find({"isbn": code})
    if existing:
        book = existing[0]
        books.update(book["id"], {"copies": book["copies"] + copies})
        return book["id"]
    return books.insert({"isbn": code, "title": title.strip(), "author": author.strip(), "copies": copies})


def get_book(database, book_id):
    return require(database, "books", book_id)


def remove_copy(database, book_id):
    """Withdraw one copy. The record goes away with the last one."""
    book = get_book(database, book_id)
    lent = database.table("loans").count({"book_id": book_id, "returned": None})
    if lent >= book["copies"]:
        raise LibraryError("every copy is out on loan")
    if book["copies"] == 1:
        database.table("books").delete(book_id)
        return 0
    database.table("books").update(book_id, {"copies": book["copies"] - 1})
    return book["copies"] - 1


def available_copies(database, book_id):
    """Copies on the shelf that are not set aside for a hold."""
    book = get_book(database, book_id)
    lent = database.table("loans").count({"book_id": book_id, "returned": None})
    set_aside = database.table("holds").count({"book_id": book_id, "status": "ready"})
    return book["copies"] - lent - set_aside
