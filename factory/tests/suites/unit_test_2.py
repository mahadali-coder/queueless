import unittest

from limits import chunk, clamp


class ClampTest(unittest.TestCase):
    def test_inside(self):
        self.assertEqual(clamp(5, 0, 10), 5)

    def test_below(self):
        self.assertEqual(clamp(-3, 0, 10), 0)

    def test_above(self):
        self.assertEqual(clamp(42, 0, 10), 10)

    def test_equal_bounds(self):
        self.assertEqual(clamp(7, 4, 4), 4)
        self.assertEqual(clamp(4, 4, 4), 4)

    def test_wrong_order(self):
        with self.assertRaises(ValueError):
            clamp(1, 10, 0)


class ChunkTest(unittest.TestCase):
    def test_even(self):
        self.assertEqual(chunk([1, 2, 3, 4], 2), [[1, 2], [3, 4]])

    def test_short_last_part(self):
        self.assertEqual(chunk([1, 2, 3, 4, 5], 2), [[1, 2], [3, 4], [5]])

    def test_size_zero(self):
        with self.assertRaises(ValueError):
            chunk([1, 2], 0)


if __name__ == "__main__":
    unittest.main()
