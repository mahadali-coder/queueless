"""The starter's make files: the Makefile and factory/factory.mk, which it includes."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAKE_FILES = ("Makefile", "factory/factory.mk")


def copy_makefiles(folder: Path) -> None:
    """Put the real Makefile and factory/factory.mk into `folder`, so `make` runs there."""
    for name in MAKE_FILES:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text((ROOT / name).read_text(encoding="utf-8"), encoding="utf-8")


def makefile_text() -> str:
    """The text of both files, the Makefile first."""
    return "\n".join((ROOT / name).read_text(encoding="utf-8") for name in MAKE_FILES)


def phony_targets() -> set[str]:
    """Every target named on a .PHONY line of either file."""
    return {word for line in makefile_text().splitlines() if line.startswith(".PHONY:")
            for word in line.split()[1:]}
