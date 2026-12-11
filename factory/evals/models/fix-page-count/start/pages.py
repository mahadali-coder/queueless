def page_count(items, per_page):
    """How many pages the items fill, with `per_page` on each page."""
    return len(items) // per_page


def page(items, number, per_page):
    """The items of page `number`; the first page is 1."""
    start = (number - 1) * per_page
    return items[start:start + per_page]
