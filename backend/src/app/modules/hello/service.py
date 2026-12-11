def greeting(name: str | None) -> str:
    """One clean line. A control character in the name becomes a space."""
    clean = "".join(char if char.isprintable() else " " for char in name or "").strip()
    return f"Hello, {clean or 'world'}!"
