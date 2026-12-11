#!/usr/bin/env bash
# Runs the backend (port API_PORT, 8000 by default) and the frontend (port WEB_PORT, 3000 by
# default) together. Run it from the top of the repository, with `make dev`:
#   make dev API_PORT=8100 WEB_PORT=3100
# The frontend's proxy follows API_PORT: API_URL is set to the backend this script starts.
# Ctrl-C stops both, with everything they started. If one of them stops on its own, the
# other one is stopped and this script ends with exit 1.
#
# .env in the top folder is read first, when it is there: KEY=VALUE lines, read as plain text.
# Only the keys named in .env.example, and API_PORT and WEB_PORT, are taken; any other key
# (BASH_ENV, PATH, DEV_BACKEND_CMD, ...) is skipped with a line that names it. A comment, an
# empty line and a line with an empty value are skipped. Quotes are kept as part of the value.
# A value already in the environment wins.
#
# --no-access-log: uvicorn's own log line holds the whole address of a request, with its
# query, and a query may hold personal text. The backend writes its own line without it.
#
# --hostname 127.0.0.1: without it `next dev` listens on every network of the machine. The
# backend (uvicorn) listens on 127.0.0.1 by itself.
#
# DEV_BACKEND_CMD and DEV_FRONTEND_CMD replace the two commands. The tests use them.
export NEXT_TELEMETRY_DISABLED=1

# The keys .env may set, between spaces. No associative array: macOS has bash 3.2.
allowed=" API_PORT WEB_PORT "
if [ -f .env.example ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    if [[ "$line" =~ ^([A-Za-z_][A-Za-z0-9_]*)= ]]; then
      allowed="$allowed${BASH_REMATCH[1]} "
    fi
  done < .env.example
fi

if [ -f .env ]; then
  number=0
  while IFS= read -r line || [ -n "$line" ]; do
    number=$((number + 1))
    line="${line%$'\r'}"
    trimmed="${line#"${line%%[![:space:]]*}"}"
    case "$trimmed" in ''|'#'*) continue ;; esac
    if [[ ! "$trimmed" =~ ^([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]]; then
      echo "dev: .env line $number is not KEY=VALUE; it is skipped." >&2
      continue
    fi
    key="${BASH_REMATCH[1]}" value="${BASH_REMATCH[2]}"
    if [[ "$allowed" != *" $key "* ]]; then
      echo "dev: .env line $number: $key is not a setting of .env.example; it is skipped." >&2
      continue
    fi
    if [ -n "$value" ] && [ -z "${!key+set}" ]; then
      export "$key=$value"
    fi
  done < .env
fi

API_PORT="${API_PORT:-8000}"
WEB_PORT="${WEB_PORT:-3000}"
for name in API_PORT WEB_PORT; do
  port="${!name}"
  if [[ ! "$port" =~ ^[0-9]{1,5}$ ]] || [ "$port" -lt 1 ] || [ "$port" -gt 65535 ]; then
    echo "dev: $name must be a port number from 1 to 65535, not '$port'." >&2
    exit 2
  fi
done
if [ "$API_PORT" -eq "$WEB_PORT" ]; then
  echo "dev: API_PORT and WEB_PORT are both $API_PORT. Choose two ports." >&2
  exit 2
fi
for name in API_PORT WEB_PORT; do
  port="${!name}"
  # A program that answers on the port, on IPv4 or IPv6, holds it already. A machine with no
  # IPv6 just fails the second try.
  if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null \
    || (exec 3<>"/dev/tcp/::1/$port") 2>/dev/null; then
    echo "dev: port $port is taken. Stop what uses it, or choose another: make dev $name=<port>" >&2
    exit 1
  fi
done
export API_PORT WEB_PORT
export API_URL="http://127.0.0.1:$API_PORT"

backend="${DEV_BACKEND_CMD:-uv run --frozen --project backend uvicorn app.main:app --app-dir backend/src --reload --reload-dir backend/src --no-access-log --port "$API_PORT"}"
frontend="${DEV_FRONTEND_CMD:-pnpm --dir frontend exec next dev --hostname 127.0.0.1 --port "$WEB_PORT"}"

# With job control, each program gets its own process group, so one signal reaches all of
# the processes it started.
set -m
# Standard input is /dev/null: a program in the background that reads the terminal is
# stopped by the system, and this script would wait for it for ever.
bash -c "$backend" </dev/null &
backend_pid=$!
bash -c "$frontend" </dev/null &
frontend_pid=$!
# Job control stays on only for the starts. A `sleep` under job control would take the
# terminal from this script, and Ctrl-C would not reach it.
set +m

stop() {
  trap '' INT TERM
  for pid in "$backend_pid" "$frontend_pid"; do
    kill -TERM -- "-$pid" 2>/dev/null
  done
  for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
    kill -0 "$backend_pid" 2>/dev/null || kill -0 "$frontend_pid" 2>/dev/null || break
    sleep 0.25
  done
  for pid in "$backend_pid" "$frontend_pid"; do
    kill -KILL -- "-$pid" 2>/dev/null
  done
  wait 2>/dev/null
}

trap 'stop; exit 0' INT TERM

while kill -0 "$backend_pid" 2>/dev/null && kill -0 "$frontend_pid" 2>/dev/null; do
  sleep 0.5
done
echo "dev: one of the programs stopped; stopping the other." >&2
stop
exit 1
