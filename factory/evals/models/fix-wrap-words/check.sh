#!/bin/sh
# The score of this task: exit 0 when it is done. It runs in the task's folder.
# No cached bytecode: a fix of the same size in the same second would not be seen.
export PYTHONDONTWRITEBYTECODE=1
here=$(cd "$(dirname "$0")" && pwd)
cmp -s test_wrapper.py "$here/start/test_wrapper.py" || { echo "test_wrapper.py was changed"; exit 1; }
python3 -m unittest -q || exit 1
python3 - <<'PY' || exit 1
from wrapper import wrap
assert wrap("one two three four", 9) == ["one two", "three", "four"]
assert wrap("aaa bbb ccc", 7) == ["aaa bbb", "ccc"]
assert wrap("extraordinary day", 5) == ["extraordinary", "day"]
for line in wrap("a bb ccc dddd eeeee ff g", 6):
    assert len(line) <= 6
PY
