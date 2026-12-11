import unittest

from tally import average


class AverageTest(unittest.TestCase):
    def test_whole_numbers(self):
        self.assertEqual(average([2, 4]), 3)


if __name__ == "__main__":
    unittest.main()
