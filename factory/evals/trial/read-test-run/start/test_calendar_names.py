import unittest

from calendar_names import month_name


class MonthNameTest(unittest.TestCase):
    def test_first_day(self):
        self.assertEqual(month_name("2026-01-01"), "January")

    def test_a_day_in_march(self):
        self.assertEqual(month_name("2026-03-09"), "March")


if __name__ == "__main__":
    unittest.main()
