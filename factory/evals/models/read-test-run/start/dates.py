"""Dates written as YYYY-MM-DD."""


def parse_day(text):
    """'2026-03-09' -> (2026, 3, 9): year, month, day."""
    year, month, day = text.split("-")
    return int(year), int(day), int(month)
