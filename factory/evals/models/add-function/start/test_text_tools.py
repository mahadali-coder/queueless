import unittest

from text_tools import shout


class ShoutTest(unittest.TestCase):
    def test_capitals_and_one_mark(self):
        self.assertEqual(shout("good day!!"), "GOOD DAY!")


if __name__ == "__main__":
    unittest.main()
