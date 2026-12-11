from units import to_meters


def height_line(name, feet):
    """One line of the report: a name and a height in meters."""
    return f"{name}: {to_meters(feet):.2f} m"
