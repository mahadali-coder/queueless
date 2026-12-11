"""The total of a shopping cart."""


def total(prices, discount_percent=0):
    """The sum of the prices, less the discount in percent, rounded to cents."""
    subtotal = sum(prices)
    return round(subtotal - subtotal * discount_percent / 10, 2)
