from client import load


def describe(path="settings.ini"):
    """One line about how the worker calls the server."""
    section = load(path)
    return f"waits {section.getint('timeout')} s, tries {section.getint('retries')} times"
