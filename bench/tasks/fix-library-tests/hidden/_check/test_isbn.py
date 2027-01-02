import unittest

from library import isbn


class IsbnTest(unittest.TestCase):
    def test_isbn13(self):
        self.assertTrue(isbn.is_valid("978-0-306-40615-7"))
        self.assertFalse(isbn.is_valid("978-0-306-40615-8"))

    def test_isbn10(self):
        self.assertTrue(isbn.is_valid("0-306-40615-2"))
        self.assertFalse(isbn.is_valid("0-306-40615-3"))

    def test_isbn10_with_x_check_digit(self):
        self.assertTrue(isbn.is_valid("0-8044-2957-X"))
        self.assertTrue(isbn.is_valid("080442957x"))
