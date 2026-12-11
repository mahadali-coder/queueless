from dates import parse_day

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]


def month_name(text):
    """The name of the month of a date."""
    _, month, _ = parse_day(text)
    return MONTHS[month - 1]
