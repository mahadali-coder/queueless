# OpenObserve on the deploy host

OpenObserve keeps the app's traces, metrics and logs on the deploy host and sends its alerts to
the app. It is optional, and its own Compose project, `<service>-observe`, beside the app's.
Alerts become GitHub issues only while the watch is on; the whole picture is in
[the observability guide](../../docs/guides/observability.md).

| File | What it is |
|---|---|
| `compose.yaml` | The one service `openobserve`: the image pinned by digest, `127.0.0.1:5080` only (`OBSERVE_PORT` changes the host port, never the address), the app's network (alias `openobserve`), `mem_limit: 1g`, retention 30 days, its own data volume |
| `observe.env.example` | The names of the settings in `~/.config/<service>-observe/observe.env` |
| `reader.env.example` | The names of the settings in `~/.config/<service>-observe/reader.env` |
| `alerts.yaml` | The alerts; the backend's closed list of names matches it |
| `apply.py` | Makes the ingest user, the retention, the alerts destination, the alerts and the dashboard. A second run prints `same` for each |
| `query.py` | Counts rows per stream; prints nothing else |
| `dashboards/app.json` | The dashboard, named after the service |

There is no collector: the app sends to OpenObserve itself, at
`http://openobserve:5080/api/default`. The guide says when to add one.

Nothing here is started by an agent or by CI. Every step below is the owner's. No value is ever
typed on a command line: values go into the files with the editor. Below, `<service>` is the
`service` of `deploy/service.yaml`, `<your host>` the deploy host as `ssh` knows it, and
`<checkout>` a clone of this repository on the host.

## Owner steps

### 1. The settings files

On the host (`ssh -t <your host>`), type each value at the editor; the values are long and
random, never on a command line. OpenObserve stops at start unless `ZO_ROOT_USER_PASSWORD`
holds a lowercase letter, an uppercase letter, a digit and a special character (8 to 128
characters). Use only letters, digits, `-` and `_`, so the special character is `-` or `_`:
Compose reads quotes, `$`, `#` and spaces in its own way, and `apply.py` refuses them.

```sh
mkdir -p ~/.config/<service>-observe && chmod 700 ~/.config/<service>-observe
git -C <checkout> fetch -q origin main
(umask 077; git -C <checkout> show origin/main:deploy/observe/observe.env.example > ~/.config/<service>-observe/observe.env)
editor ~/.config/<service>-observe/observe.env
(umask 077; git -C <checkout> show origin/main:deploy/observe/reader.env.example > ~/.config/<service>-observe/reader.env)
ls -l ~/.config/<service>-observe
```

Expected: both files `-rw-------`.

Leave `OBSERVE_INGEST_PASSWORD` empty in `observe.env`: `apply.py` (step 3) makes the ingest
user and writes its ingest passcode there. `OBSERVE_INGEST_USER` is a new address of its own,
never the root one. `OBSERVE_APP_NETWORK` is `<service>_default` and `OBSERVE_VOLUME`
`<service>-observe-data`. `reader.env` stays empty: this OpenObserve version has no read-only
role (see "Counting rows" below).

Undo: `rm -r ~/.config/<service>-observe` (only after step 2's undo).

### 2. The first `up -d`

The app must already run, so its network `<service>_default` exists.

```sh
ssh <your host> 'd=$(mktemp -d) && git -C <checkout> fetch -q origin main && git -C <checkout> archive origin/main deploy/observe deploy/service.yaml | tar -x -C "$d" && docker compose --env-file ~/.config/<service>-observe/observe.env -p <service>-observe -f "$d/deploy/observe/compose.yaml" up -d; rm -r "$d"; docker ps --filter label=com.docker.compose.project=<service>-observe --format "{{.Names}} {{.Status}} {{.Ports}}"'
```

Expected: `openobserve` `Up`, with the ports shown as `127.0.0.1:5080->5080/tcp` only. The
checkout is not changed, because the files come from `git archive`.

Undo: stop it, and keep its data:

```sh
ssh <your host> 'docker stop $(docker ps -q --filter label=com.docker.compose.project=<service>-observe)'
```

Start it again with the same `up -d` command. Never `down -v`: it deletes the volume
`<service>-observe-data`, and with it every trace, metric, log and setting.

### 3. `apply.py`

```sh
ssh <your host> 'd=$(mktemp -d) && git -C <checkout> archive origin/main deploy/observe deploy/service.yaml | tar -x -C "$d" && python3 "$d/deploy/observe/apply.py" --env ~/.config/<service>-observe/observe.env --alerts "$d/deploy/observe/alerts.yaml" --service <service> --stream app; rm -r "$d"'
```

`--stream` is the app's `OBSERVE_STREAM` (`app` unless you changed it). The slow-request limit
is `request_p95_seconds` of `deploy/service.yaml` (`--service-yaml` names another file).

Expected: one line per user, stream, template, destination, alert and dashboard, each `created`;
it also says on stderr that the ingest passcode is now in `observe.env`. A second run prints
`same` for each and keeps the passcode.

When the passcode in `observe.env` no longer works, `apply.py` stops and changes nothing. To make
a new one, empty `OBSERVE_INGEST_PASSWORD` in `observe.env` and run it again (`user ingest
updated`); then copy it to the app's settings again (step 4). It only ever deletes the user it
made itself. When OpenObserve is not running it prints one line,
`apply: OpenObserve not reachable at <url>`, and exits 1. `--url` takes plain `http://` only
for `127.0.0.1`, `localhost` or `[::1]`; another host needs `https://`, so the root login never
crosses a network in clear. If the ingest user is gone (OpenObserve rebuilt), it makes the user
again, replaces the old passcode in `observe.env` and says so.

Undo: in the web page (step 5), delete the alerts, the destination `app-alerts`, its template,
the dashboard `<service>` and the ingest user. The data stays.

On a first install the watch can show `observe:no-data` firing, because its first check ran a few
seconds after the app first sent data. It is a false alarm that clears in about 60 minutes.

### 4. The app's settings

Open the app's settings file on the host (`APP_ENV_FILE`) in the editor:
`ssh -t <your host> 'editor <the app settings file>'`. Add:

- `OBSERVE_ALERT_TOKEN=<the same value as in observe.env>`;
- `OTEL_EXPORTER_OTLP_ENDPOINT=http://openobserve:5080/api/default`;
- `OBSERVE_INGEST_USER` and `OBSERVE_INGEST_PASSWORD`, the same values as in `observe.env` (the
  password is the passcode `apply.py` wrote). To copy them without showing them, after checking
  that the settings file has no such lines yet:
  `grep -E '^OBSERVE_INGEST_(USER|PASSWORD)=' ~/.config/<service>-observe/observe.env >> <the app settings file>`.

The new values count from the next release that starts. Undo: delete those lines (an empty
`OTEL_EXPORTER_OTLP_ENDPOINT` sends nothing); they count from the next release.

### 5. The tunnel to the web page

`ssh -L 5080:127.0.0.1:5080 <your host>`, then `http://localhost:5080` in a browser on your own
machine; log in as root. Close the ssh session to close the tunnel.

## Counting rows

Count rows in the web page, over the tunnel of step 5: in Logs and Traces, pick the stream
`app` and the last hour, and read the count of rows; search the marker word of a test request
in each stream over 24 hours, where the count must be 0. Note only the counts.

`query.py` does the same from the command line (`rows_last_hour`, `marker <word>`,
`summary_7d`; `<stream>/<type> <count>` lines only), reading only `reader.env`. It refuses
(exit 2, no search) a credential that can list users, and with OpenObserve v1.1.0 every login
that can search can also list users, so for now it refuses each one. It is kept for a later
OpenObserve version with a read-only role.

## Good to know

- The port is on the host's loopback only. Nothing outside the host reaches OpenObserve; the
  app reaches it on its own network.
- OpenObserve joins the app's network `<service>_default` from outside. A change to that network
  (the app's project removed and started again) needs OpenObserve started again: the same
  `up -d` command as in step 2.
- **The SSRF checks are off.** OpenObserve v1.1.0 refuses an alert webhook to a private
  address, and the app is only on a private address, so `compose.yaml` sets
  `ZO_SKIP_SSRF_CHECKS: "true"`; without it no alert reaches the app. With the checks off,
  anyone with an OpenObserve login can point a destination at any private address the
  container reaches, and in v1.1.0 every login is an admin, the ingest user included. So keep
  the port on loopback and the logins in `-rw-------` files, and do not add other destinations.
- OpenObserve's data is not backed up; rebuild with `up -d` and `apply.py`.
- Retention: 30 days for everything (`ZO_COMPACT_DATA_RETENTION_DAYS`), and per stream from
  `apply.py`.
- The image is pinned by digest here and in `factory/tools.yaml`. To change the version, change
  both, and run the tests.
