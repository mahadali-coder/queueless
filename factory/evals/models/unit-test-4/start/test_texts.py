import unittest

from texts import pad_left


class PadLeftTest(unittest.TestCase):
    def test_default_fill(self):
        self.assertEqual(pad_left("ab", 4), "  ab")


if __name__ == "__main__":
    unittest.main()
