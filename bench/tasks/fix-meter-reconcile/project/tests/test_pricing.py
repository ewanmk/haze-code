import unittest

from meterbill import pricing


class PricingTest(unittest.TestCase):
    def test_flex_has_no_free_units(self):
        self.assertEqual(pricing.charge("flex", "day_pass", 2), 3600)

    def test_resident_allowance(self):
        self.assertEqual(pricing.charge("resident", "day_pass", 12), 1800)
        self.assertEqual(pricing.charge("resident", "day_pass", 3), 0)

    def test_tax_rounds_half_up(self):
        self.assertEqual(pricing.tax_on(50, 19), 10)
        self.assertEqual(pricing.tax_on(1000, 19), 190)


if __name__ == "__main__":
    unittest.main()
