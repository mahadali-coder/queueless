import unittest

from pages import page, page_count


class PagesTest(unittest.TestCase):
    def test_exact_pages(self):
        self.assertEqual(page_count([1, 2, 3, 4], 2), 2)

    def test_ten_items_three_per_page(self):
        self.assertEqual(page_count(list(range(10)), 3), 4)

    def test_second_page(self):
        self.assertEqual(page([1, 2, 3, 4, 5], 2, 2), [3, 4])

    def test_last_page_is_short(self):
        self.assertEqual(page([1, 2, 3, 4, 5], 3, 2), [5])


if __name__ == "__main__":
    unittest.main()
