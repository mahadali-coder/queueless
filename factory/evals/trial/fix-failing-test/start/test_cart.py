import unittest

from cart import total


class TotalTest(unittest.TestCase):
    def test_no_discount(self):
        self.assertEqual(total([1.5, 2.5]), 4.0)

    def test_ten_percent_off(self):
        self.assertEqual(total([10, 20, 70], 10), 90.0)


if __name__ == "__main__":
    unittest.main()
