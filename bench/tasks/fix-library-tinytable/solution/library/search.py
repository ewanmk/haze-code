"""Catalogue search."""


def _rank(book, query, words):
    title = book["title"].lower()
    if title.startswith(query):
        return 0
    if all(word in title for word in words):
        return 1
    return 2


def search(database, query, limit=20):
    query = " ".join(query.lower().split())
    words = query.split()
    if not words:
        return []

    def matches(book):
        haystack = f"{book['title']} {book['author']}".lower()
        return all(word in haystack for word in words)

    found = list(database.table("books").select(matches))
    found.sort(key=lambda b: (_rank(b, query, words), b["title"].lower()))
    return found[:limit]
