import unittest

from slugs import slugify


class SlugifyTest(unittest.TestCase):
    def test_two_words(self):
        self.assertEqual(slugify("good morning"), "good-morning")

    def test_capital_letters_are_lowered(self):
        self.assertEqual(slugify("Good Morning"), "good-morning")

    def test_runs_of_spaces_and_punctuation_make_one_dash(self):
        self.assertEqual(slugify("a   b"), "a-b")
        self.assertEqual(slugify("Hi, friend!"), "hi-friend")

    def test_digits_are_kept(self):
        self.assertEqual(slugify("Route 66"), "route-66")

    def test_empty_text(self):
        self.assertEqual(slugify(""), "")


if __name__ == "__main__":
    unittest.main()
