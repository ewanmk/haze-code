import unittest
from datetime import date

from meterbill import reconcile
from meterbill.models import Invoice, Payment


def invoice(number, customer, total, issued=date(2026, 4, 1)):
    return Invoice(number, customer, "2026-03", issued, date(2026, 4, 15), total)


class ReconcileTest(unittest.TestCase):
    def test_reference_wins(self):
        invoices = [invoice("INV-000001", "C1", 500), invoice("INV-000002", "C1", 500)]
        result = reconcile.match_payments(invoices, [Payment("P1", "C1", 500, date(2026, 4, 2), "inv 000002")])
        self.assertEqual(result.matches, [("P1", "INV-000002", 500)])

    def test_overpayment_becomes_credit(self):
        result = reconcile.match_payments(
            [invoice("INV-000001", "C1", 500)], [Payment("P1", "C1", 800, date(2026, 4, 2), "INV-000001")])
        self.assertEqual(result.credit, {"C1": 300})
        self.assertEqual(result.open_amounts, {})


if __name__ == "__main__":
    unittest.main()
