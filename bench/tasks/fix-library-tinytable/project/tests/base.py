import unittest
from datetime import date

from library import books, members
from library.db import open_database

ISBNS = ["9780306406157", "9781861972712", "9780131103627", "9780201633610", "9780262033848", "0306406152",
         "9780596007126", "9781449355739"]


class LibraryCase(unittest.TestCase):
    def setUp(self):
        self.db = open_database()
        self.today = date(2026, 3, 3)  # a Tuesday

    def book(self, number=0, title="Some Book", author="Some Author", copies=1):
        return books.add_book(self.db, ISBNS[number], title, author, copies)

    def member(self, name="Sam", tier="standard"):
        return members.add_member(self.db, name, f"{name.lower()}@example.org", tier)
