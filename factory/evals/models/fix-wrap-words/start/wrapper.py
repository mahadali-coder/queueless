def wrap(text, width):
    """The words of the text in lines of at most `width` characters. A word longer than
    the width stands alone on its line."""
    lines = []
    line = ""
    for word in text.split():
        if line and len(line) + len(word) > width:
            lines.append(line)
            line = word
        elif line:
            line += " " + word
        else:
            line = word
    if line:
        lines.append(line)
    return lines
