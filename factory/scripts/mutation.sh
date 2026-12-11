#!/bin/sh
# `make mutation`: changes the backend services in small ways (mutmut) and runs the backend
# tests on each change. Run it from the top of the repository.
# mutmut changes only the code inside functions. With no function in the services it stops
# with an error, and a project that has no service yet would get a failed run every week. So
# this script looks first: a line that starts with `def` or `async def` (after any spaces) in
# a .py file below backend/src/app/services/, or in the service.py of a module. With none it
# says so in one line and ends well. Comments, constants and imports are not such a line. A
# line of a docstring that starts with `def ` counts as one: mutmut then runs and decides.
set -eu

if ! grep -rsqE --include='*.py' '^[[:space:]]*(async[[:space:]]+)?def[[:space:]]' \
    backend/src/app/services backend/src/app/modules/*/service.py; then
  echo "mutation: there is no service code to change yet"
  exit 0
fi
cd backend
uv run --frozen mutmut run
uv run --frozen mutmut results
