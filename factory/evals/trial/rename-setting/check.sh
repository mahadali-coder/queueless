#!/bin/sh
# The score of this task: exit 0 when it is done. It runs in the task's folder.
# No cached bytecode: a fix of the same size in the same second would not be seen.
export PYTHONDONTWRITEBYTECODE=1
here=$(cd "$(dirname "$0")" && pwd)
cmp -s test_settings.py "$here/start/test_settings.py" || { echo "test_settings.py was changed"; exit 1; }
python3 -m unittest -q || exit 1
python3 - <<'PY' || exit 1
import os
import tempfile
from client import timeout
from worker import describe
with tempfile.TemporaryDirectory() as folder:
    path = os.path.join(folder, "other.ini")
    with open(path, "w") as file:
        file.write("[client]\ntimeout_seconds = 7\nretries = 2\n")
    assert timeout(path) == 7
    assert describe(path) == "waits 7 s, tries 2 times"
PY
