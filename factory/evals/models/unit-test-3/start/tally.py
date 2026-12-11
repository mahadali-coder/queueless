def average(numbers):
    """The mean of the numbers, or None for an empty list."""
    if not numbers:
        return None
    return sum(numbers) / len(numbers)


def most_common(items):
    """The item that appears most often. On a tie, the one that comes first in the list."""
    best = None
    best_count = 0
    for item in items:
        count = items.count(item)
        if count > best_count:
            best, best_count = item, count
    return best
