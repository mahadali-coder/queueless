import unittest

from wrapper import wrap


class WrapTest(unittest.TestCase):
    def test_short_text_is_one_line(self):
        self.assertEqual(wrap("one two", 20), ["one two"])

    def test_a_word_that_just_does_not_fit(self):
        self.assertEqual(wrap("aaa bbb", 6), ["aaa", "bbb"])

    def test_empty_text(self):
        self.assertEqual(wrap("", 5), [])


if __name__ == "__main__":
    unittest.main()
