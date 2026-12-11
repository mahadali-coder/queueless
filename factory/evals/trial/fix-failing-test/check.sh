#!/bin/sh
# The score of this task: exit 0 when it is done. It runs in the task's folder.
# No cached bytecode: a fix of the same size in the same second would not be seen.
export PYTHONDONTWRITEBYTECODE=1
here=$(cd "$(dirname "$0")" && pwd)
cmp -s test_cart.py "$here/start/test_cart.py" || { echo "test_cart.py was changed"; exit 1; }
python3 -m unittest -q || exit 1
python3 - <<'PY' || exit 1
from cart import total
assert total([200], 25) == 150.0
assert total([0.1, 0.2]) == 0.3
assert total([], 50) == 0
PY
