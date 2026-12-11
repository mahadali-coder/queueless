import unittest

from tally import average, most_common


class AverageTest(unittest.TestCase):
    def test_whole_numbers(self):
        self.assertEqual(average([2, 4]), 3)

    def test_not_a_whole_number(self):
        self.assertAlmostEqual(average([1, 2, 2]), 5 / 3)

    def test_empty(self):
        self.assertIsNone(average([]))


class MostCommonTest(unittest.TestCase):
    def test_clear_winner(self):
        self.assertEqual(most_common(["a", "b", "b"]), "b")

    def test_empty(self):
        self.assertIsNone(most_common([]))

    def test_tie_goes_to_the_first(self):
        self.assertEqual(most_common(["x", "y"]), "x")


if __name__ == "__main__":
    unittest.main()
