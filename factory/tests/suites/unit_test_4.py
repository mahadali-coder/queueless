import unittest

from texts import is_palindrome, pad_left


class PadLeftTest(unittest.TestCase):
    def test_default_fill(self):
        self.assertEqual(pad_left("ab", 4), "  ab")

    def test_other_fill(self):
        self.assertEqual(pad_left("7", 3, "0"), "007")

    def test_already_wide_enough(self):
        self.assertEqual(pad_left("plain", 3), "plain")

    def test_empty_fill_is_refused(self):
        with self.assertRaises(ValueError):
            pad_left("a", 3, "")

    def test_two_character_fill_is_refused(self):
        with self.assertRaises(ValueError):
            pad_left("a", 3, "ab")


class PalindromeTest(unittest.TestCase):
    def test_mixed_case(self):
        self.assertTrue(is_palindrome("Racecar"))

    def test_spaces_and_punctuation(self):
        self.assertTrue(is_palindrome("Was it a car, or a cat I saw?"))

    def test_digits_that_are_not_a_palindrome(self):
        self.assertFalse(is_palindrome("1234"))

    def test_plain_non_palindrome(self):
        self.assertFalse(is_palindrome("plain"))


if __name__ == "__main__":
    unittest.main()
