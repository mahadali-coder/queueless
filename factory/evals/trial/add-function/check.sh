#!/bin/sh
# The score of this task: exit 0 when it is done. It runs in the task's folder.
# No cached bytecode: a fix of the same size in the same second would not be seen.
export PYTHONDONTWRITEBYTECODE=1
# The old test is run by its name: it must still be there and pass.
python3 -m unittest -q test_text_tools.ShoutTest.test_capitals_and_one_mark || { echo "the old test is missing or fails"; exit 1; }
# A new test, whatever its name, must call word_count (read from the loaded tests, not grep).
python3 - <<'PY' || { echo "no test for word_count"; exit 1; }
import inspect, unittest
import test_text_tools
old = "test_capitals_and_one_mark"
found = False
for case in vars(test_text_tools).values():
    if isinstance(case, type) and issubclass(case, unittest.TestCase):
        for name, method in vars(case).items():
            if name.startswith("test") and name != old and "word_count(" in inspect.getsource(method):
                found = True
raise SystemExit(0 if found else 1)
PY
python3 -m unittest -q || exit 1
python3 - <<'PY' || exit 1
from text_tools import shout, word_count
assert word_count("  one  two\nthree\tfour ") == 4
assert word_count("") == 0
assert word_count(" \n\t ") == 0
assert word_count("single") == 1
assert shout("hi") == "HI!"
PY
