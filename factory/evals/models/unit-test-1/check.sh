#!/bin/sh
# The score of this task: exit 0 when it is done. It runs in the task's folder.
# No cached bytecode: a fix of the same size in the same second would not be seen.
export PYTHONDONTWRITEBYTECODE=1
here=$(cd "$(dirname "$0")" && pwd)
python3 "$here/../rules.py" tests test_slugs.py slugs.py "$here/start" 3 'text.lower()=>text' '"-".join=>"_".join' '[a-z0-9]+=>[a-z]+'
