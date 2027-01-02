from datetime import date, timedelta

from library import loans, members
from library.errors import LibraryError

from .base import LibraryCase


class LoanTest(LibraryCase):
    def test_due_in_three_weeks(self):
        loan = loans.lend(self.db, self.book(), self.member(), self.today)
        self.assertEqual(self.db.table("loans").get(loan)["due"], "2026-03-24")

    def test_due_date_skips_closed_days(self):
        self.assertEqual(loans.due_date(date(2026, 3, 8)), date(2026, 3, 31))
        self.assertEqual(loans.due_date(date(2026, 4, 10)), date(2026, 5, 2))

    def test_standard_limit_is_three(self):
        member = self.member()
        for number in range(3):
            loans.lend(self.db, self.book(number), member, self.today)
        with self.assertRaises(LibraryError):
            loans.lend(self.db, self.book(3), member, self.today)

    def test_junior_limit_is_two(self):
        member = self.member(tier="junior")
        loans.lend(self.db, self.book(0), member, self.today)
        loans.lend(self.db, self.book(1), member, self.today)
        with self.assertRaises(LibraryError):
            loans.lend(self.db, self.book(2), member, self.today)

    def test_debtors_cannot_borrow(self):
        member = self.member()
        members.charge(self.db, member, 500)
        with self.assertRaises(LibraryError):
            loans.lend(self.db, self.book(), member, self.today)

    def test_renew_twice_only(self):
        loan = loans.lend(self.db, self.book(), self.member(), self.today)
        loans.renew(self.db, loan, self.today + timedelta(days=7))
        self.assertEqual(loans.renew(self.db, loan, self.today + timedelta(days=14)), "2026-04-07")
        with self.assertRaises(LibraryError):
            loans.renew(self.db, loan, self.today + timedelta(days=21))
