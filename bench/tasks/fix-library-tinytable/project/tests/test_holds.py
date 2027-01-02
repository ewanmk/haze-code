from datetime import timedelta

from library import holds, loans
from library.errors import LibraryError

from .base import LibraryCase


class HoldTest(LibraryCase):
    def setUp(self):
        super().setUp()
        self.b = self.book()
        self.ann, self.bo, self.cy = self.member("Ann"), self.member("Bo"), self.member("Cy")
        self.loan = loans.lend(self.db, self.b, self.ann, self.today)

    def status(self, hold):
        return self.db.table("holds").get(hold)["status"]

    def test_first_come_first_served(self):
        first = holds.place_hold(self.db, self.b, self.cy, self.today)
        second = holds.place_hold(self.db, self.b, self.bo, self.today + timedelta(days=1))
        loans.give_back(self.db, self.loan, self.today + timedelta(days=2))
        self.assertEqual((self.status(first), self.status(second)), ("ready", "waiting"))

    def test_no_renewal_while_somebody_waits(self):
        holds.place_hold(self.db, self.b, self.bo, self.today)
        with self.assertRaises(LibraryError):
            loans.renew(self.db, self.loan, self.today)

    def test_cancelled_hold_does_not_block_renewal(self):
        hold = holds.place_hold(self.db, self.b, self.bo, self.today)
        holds.cancel_hold(self.db, hold, self.today)
        loans.renew(self.db, self.loan, self.today)

    def test_set_aside_copy_is_not_lent_to_others(self):
        holds.place_hold(self.db, self.b, self.bo, self.today)
        loans.give_back(self.db, self.loan, self.today)
        with self.assertRaises(LibraryError):
            loans.lend(self.db, self.b, self.cy, self.today)
        loans.lend(self.db, self.b, self.bo, self.today)

    def test_uncollected_hold_passes_on(self):
        first = holds.place_hold(self.db, self.b, self.bo, self.today)
        second = holds.place_hold(self.db, self.b, self.cy, self.today)
        loans.give_back(self.db, self.loan, self.today)
        self.assertEqual(holds.expire(self.db, self.today + timedelta(days=7)), 0)
        self.assertEqual(holds.expire(self.db, self.today + timedelta(days=8)), 1)
        self.assertEqual((self.status(first), self.status(second)), ("expired", "ready"))
