#!/bin/sh
# The score of this task: exit 0 when it is done. It runs in the task's folder.
# No cached bytecode: a fix of the same size in the same second would not be seen.
export PYTHONDONTWRITEBYTECODE=1
here=$(cd "$(dirname "$0")" && pwd)
python3 "$here/../rules.py" tests test_limits.py limits.py "$here/start" 3 'max(low, min(value, high))=>min(low, max(value, high))' 'if low > high:=>if low >= high:' 'i + size]=>i + size - 1]'
