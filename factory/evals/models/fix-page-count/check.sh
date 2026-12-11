#!/bin/sh
# The score of this task: exit 0 when it is done. It runs in the task's folder.
# No cached bytecode: a fix of the same size in the same second would not be seen.
export PYTHONDONTWRITEBYTECODE=1
here=$(cd "$(dirname "$0")" && pwd)
cmp -s test_pages.py "$here/start/test_pages.py" || { echo "test_pages.py was changed"; exit 1; }
python3 -m unittest -q || exit 1
python3 - <<'PY' || exit 1
from pages import page_count
assert page_count([], 5) == 0
assert page_count([1], 5) == 1
assert page_count(list(range(9)), 3) == 3
assert page_count(list(range(11)), 5) == 3
PY
