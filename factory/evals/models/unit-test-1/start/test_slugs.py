import unittest

from slugs import slugify


class SlugifyTest(unittest.TestCase):
    def test_two_words(self):
        self.assertEqual(slugify("good morning"), "good-morning")


if __name__ == "__main__":
    unittest.main()
