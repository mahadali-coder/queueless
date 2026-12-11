#!/bin/sh
# The score of this task: exit 0 when it is done. It runs in the task's folder.
# No cached bytecode: a fix of the same size in the same second would not be seen.
export PYTHONDONTWRITEBYTECODE=1
here=$(cd "$(dirname "$0")" && pwd)
cmp -s test_units.py "$here/start/test_units.py" || { echo "test_units.py was changed"; exit 1; }
python3 -m unittest -q || exit 1
python3 - <<'PY' || exit 1
from report import height_line
from track import track_length
from units import to_meters
try:
    to_meters(1)
except TypeError:
    pass
else:
    raise SystemExit("to_meters still has a default unit")
assert abs(to_meters(1, "in") - 0.0254) < 1e-9
assert track_length(1, 100) == 30.48
assert height_line("tree", 30) == "tree: 9.14 m"
PY
