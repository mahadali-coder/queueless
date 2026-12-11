"""Pure text edits of the starter's files. Each takes the old text and returns the new text."""
from __future__ import annotations

import re

HANDLE = re.compile(r"@[A-Za-z0-9-]+(/[A-Za-z0-9-]+)?")
KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
BAD_VALUE = ("\n", "\r", "#", '"', "'", "$")


def _handle(handle: str) -> str:
    if not HANDLE.fullmatch(handle):
        raise ValueError(f"{handle!r} is not a GitHub login or team (for example @name or "
                         "@org/team)")
    return handle


def set_codeowners(text: str, handle: str) -> str:
    """Every `@login` on a rule line becomes `handle`; comments and blank lines stay."""
    _handle(handle)
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.strip() and not line.lstrip().startswith("#"):
            lines[i] = HANDLE.sub(lambda _: handle, line)
    return "".join(lines)


def set_service_owners(text: str, handle: str) -> str:
    """The `owner:` and `alert_owner:` values of deploy/service.yaml; comments stay."""
    _handle(handle)
    new = text
    for key in ("owner", "alert_owner"):
        new, count = re.subn(rf'^{key}: "[^"\n]*"', lambda _, k=key: f'{k}: "{handle}"', new,
                             flags=re.M)
        if count != 1:
            raise ValueError(f"deploy/service.yaml: the line '{key}: ...' is found {count} "
                             "times, not once")
    return new


def set_service_owner_table(text: str, handle: str) -> str:
    """The two owner cells of the table in deploy/README.md."""
    _handle(handle)
    new = text
    for key in ("owner", "alert_owner"):
        new, count = re.subn(rf"^(\|[^|\n]*\| `{key}` \| )`[^`\n]*`( \|)$",
                             lambda m: f"{m.group(1)}`{handle}`{m.group(2)}", new, flags=re.M)
        if count != 1:
            raise ValueError(f"deploy/README.md: the table row for `{key}` is found {count} "
                             "times, not once")
    return new


def readme_stub(name: str) -> str:
    return (f"# {name}\n\nStarted from the factory starter.\n\n"
            "## Run it\n\n- `make dev` starts the app.\n- `make test` runs the tests.\n\n"
            "## Work on it\n\nRun `make next` to pick the next task. How the work goes: "
            "[how we work](docs/guides/how-we-work.md).\n\n"
            "## Owners\n\nWho owns what: [OWNERS.md](OWNERS.md).\n")


def licence_all_rights_reserved(holder: str, year: int) -> str:
    return f"Copyright {year} {holder}. All rights reserved.\n"


def drop_part(config: str, part: str) -> str:
    """Take `part` out of the PRODUCT_PARTS line. A part that is not there stays gone."""
    lines = config.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.startswith("PRODUCT_PARTS="):
            words = [w for w in line[len("PRODUCT_PARTS="):].split() if w != part]
            lines[i] = "PRODUCT_PARTS=" + " ".join(words) + "\n"
            return "".join(lines)
    raise ValueError("the settings file has no PRODUCT_PARTS line")


def get_setting(config: str, key: str) -> str | None:
    """The value of the first uncommented `KEY=` line, or None."""
    for line in config.splitlines():
        if line.startswith(key + "="):
            return line[len(key) + 1:]
    return None


def set_setting(config: str, key: str, value: str) -> str:
    """Set `KEY=value` on the first uncommented `KEY=` line, or just below a commented
    `# KEY=` example. A key the file does not have is refused."""
    if not KEY.fullmatch(key):
        raise ValueError(f"{key!r} is not a setting name")
    if (any(bad in value for bad in BAD_VALUE) or not value.isprintable()
            or len(value.splitlines()) > 1):
        raise ValueError(f"the value for {key} may not hold a line break, a control "
                         "character, #, a quote or $")
    lines = config.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.startswith(key + "="):
            lines[i] = f"{key}={value}\n"
            return "".join(lines)
    for i, line in enumerate(lines):
        if line.startswith(f"# {key}="):
            lines.insert(i + 1, f"{key}={value}\n")
            return "".join(lines)
    raise ValueError(f"the settings file has no {key} line")
