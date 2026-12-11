from units import to_meters


def track_length(laps, lap_feet):
    """The length of a run of laps, in meters, rounded to centimeters."""
    return round(to_meters(laps * lap_feet), 2)
