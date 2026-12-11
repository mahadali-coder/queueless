#!/bin/sh
# The score of this task: exit 0 when it is done. It runs in the task's folder.
# No cached bytecode: a fix of the same size in the same second would not be seen.
export PYTHONDONTWRITEBYTECODE=1
here=$(cd "$(dirname "$0")" && pwd)
python3 "$here/../rules.py" tests test_texts.py texts.py "$here/start" 3 'c.lower() for c in text if c.isalnum()=>c for c in text if c.isalnum()' 'c.isalnum()=>c.isalpha()' 'width - len(text))=>width - len(text) - 1)' 'if len(fill) != 1:=>if len(fill) > 1:'
