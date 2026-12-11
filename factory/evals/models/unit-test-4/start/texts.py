def is_palindrome(text):
    """True when letters and digits read the same both ways. Case and other marks are ignored."""
    chars = [c.lower() for c in text if c.isalnum()]
    return chars == chars[::-1]


def pad_left(text, width, fill=" "):
    """The text with `fill` added on the left up to `width`. Fill is one character."""
    if len(fill) != 1:
        raise ValueError("fill must be one character")
    return fill * max(0, width - len(text)) + text
