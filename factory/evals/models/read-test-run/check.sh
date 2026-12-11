#!/bin/sh
# The score of this task: exit 0 when it is done. It runs in the task's folder.
# No cached bytecode: a fix of the same size in the same second would not be seen.
export PYTHONDONTWRITEBYTECODE=1
here=$(cd "$(dirname "$0")" && pwd)
cmp -s test_calendar_names.py "$here/start/test_calendar_names.py" \
  || { echo "test_calendar_names.py was changed"; exit 1; }
python3 -m unittest -q || exit 1
python3 - <<'PY' || exit 1
from calendar_names import month_name
from dates import parse_day
assert parse_day("2026-12-01") == (2026, 12, 1)
assert parse_day("1999-02-28") == (1999, 2, 28)
assert month_name("2026-11-30") == "November"
PY
