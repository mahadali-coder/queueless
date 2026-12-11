"""The starter's LICENSE is a plain notice until the owner sets licence terms."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.starter_only
ROOT = Path(__file__).resolve().parents[2]
NOTICE = "All rights reserved. No licence is granted yet.\n"


def test_the_licence_is_only_the_notice() -> None:
    assert (ROOT / "LICENSE").read_text() == NOTICE
