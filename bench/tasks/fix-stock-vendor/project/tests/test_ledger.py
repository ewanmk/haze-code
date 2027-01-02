import tempfile
import unittest

from stockroom.ledger import Ledger
from stockroom.models import Movement
from stockroom.storage import Store


class LedgerTest(unittest.TestCase):
    def test_same_line_is_booked_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Store(tmp))
            movement = Movement("X", 5, "2026-01-01", "delivery", key="DN-1#1")
            self.assertTrue(ledger.record(movement))
            self.assertFalse(ledger.record(movement))
            self.assertEqual(ledger.on_hand()["X"], 5)

    def test_adjustments_are_never_deduplicated(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Store(tmp))
            for _ in range(2):
                ledger.record(Movement("X", -1, "2026-01-01", "adjust"))
            self.assertEqual(ledger.on_hand()["X"], -2)


if __name__ == "__main__":
    unittest.main()
