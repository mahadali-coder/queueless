def report(inventory):
    """One line per item, in alphabetical order: name: count."""
    lines = [f"{name}: {count}" for name, count in sorted(inventory.counts.items())]
    return "\n".join(lines)
