def clamp(value, low, high):
    """The value, held between low and high. Low above high is an error."""
    if low > high:
        raise ValueError("low is above high")
    return max(low, min(value, high))


def chunk(items, size):
    """The list cut into lists of `size`; the last one may be shorter. Size 1 or more."""
    if size < 1:
        raise ValueError("size must be 1 or more")
    return [items[i:i + size] for i in range(0, len(items), size)]
