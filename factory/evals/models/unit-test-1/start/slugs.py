import re


def slugify(text):
    """Lower-case words joined by single dashes; anything but letters and digits separates."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    return "-".join(words)
