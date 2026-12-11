#!/bin/sh
# The score of this task: exit 0 when it is done. It runs in the task's folder.
# No cached bytecode: a fix of the same size in the same second would not be seen.
export PYTHONDONTWRITEBYTECODE=1
here=$(cd "$(dirname "$0")" && pwd)
python3 "$here/../rules.py" tests test_tally.py tally.py "$here/start" 3 'sum(numbers) / len(numbers)=>sum(numbers) // len(numbers)' 'count > best_count=>count >= best_count' 'return None\n    return sum=>return 0\n    return sum'
