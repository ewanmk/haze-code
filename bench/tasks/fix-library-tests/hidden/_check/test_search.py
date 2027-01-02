from library.search import search

from .base import LibraryCase


class SearchTest(LibraryCase):
    def setUp(self):
        super().setUp()
        self.book(0, "The Art of Gardens", "Ida Stone")
        self.book(1, "Gardens in Winter", "Per Holm")
        self.book(2, "Birdsong", "Mary Gardens")
        self.book(3, "Allotments and Gardens", "Jon Berg")

    def titles(self, query):
        return [b["title"] for b in search(self.db, query)]

    def test_ranking(self):
        self.assertEqual(self.titles("gardens"),
                         ["Gardens in Winter", "Allotments and Gardens", "The Art of Gardens", "Birdsong"])

    def test_all_words_must_match(self):
        self.assertEqual(self.titles("GARDENS holm"), ["Gardens in Winter"])

    def test_empty_query(self):
        self.assertEqual(self.titles("   "), [])
