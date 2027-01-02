import unittest
from datetime import date

from library.fines import fine_for

DUE = date(2026, 3, 10)  # Tuesday


class FineTest(unittest.TestCase):
    def test_on_time(self):
        self.assertEqual(fine_for(DUE, DUE, "standard"), 0)

    def test_two_days_late_is_free(self):
        self.assertEqual(fine_for(DUE, date(2026, 3, 12), "standard"), 0)

    def test_third_day_charges_all_three(self):
        self.assertEqual(fine_for(DUE, date(2026, 3, 13), "standard"), 75)

    def test_closed_days_are_free(self):
        # Wed to the following Tue: Sunday and Monday do not count
        self.assertEqual(fine_for(DUE, date(2026, 3, 17), "standard"), 125)

    def test_junior_rate(self):
        self.assertEqual(fine_for(DUE, date(2026, 3, 13), "junior"), 30)

    def test_cap(self):
        self.assertEqual(fine_for(DUE, date(2026, 9, 1), "standard"), 1000)
