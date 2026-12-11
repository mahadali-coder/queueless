"""Small helpers for text."""


def shout(text):
    """The text in capitals, with one exclamation mark at the end."""
    return text.upper().rstrip("!") + "!"
