"""Test helper: run the gate with a given settings file. Used by a hook inside a test."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import check  # noqa: E402

sys.exit(check.main(sys.argv[2:], config_file=Path(sys.argv[1])))
