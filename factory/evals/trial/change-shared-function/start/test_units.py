import unittest

from track import track_length
from units import to_meters

from report import height_line


class UnitsTest(unittest.TestCase):
    def test_feet(self):
        self.assertAlmostEqual(to_meters(10, "ft"), 3.048)

    def test_inches(self):
        self.assertAlmostEqual(to_meters(12, "in"), 0.3048)

    def test_unknown_unit(self):
        with self.assertRaises(ValueError):
            to_meters(1, "yd")

    def test_callers_keep_their_results(self):
        self.assertEqual(track_length(4, 1000), 1219.2)
        self.assertEqual(height_line("door", 7), "door: 2.13 m")


if __name__ == "__main__":
    unittest.main()
