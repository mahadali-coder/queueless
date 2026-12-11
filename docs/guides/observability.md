# Observability: OpenObserve and the alerts

Alerts become GitHub issues only while the watch is on (`deploy/watch/README.md`). With the watch off, look in OpenObserve yourself.

The app sends its traces, metrics and logs to OpenObserve on its own deploy host, through
OpenTelemetry. OpenObserve keeps them for 30 days, shows them in a web page and runs four
alerts. Each alert calls the backend's `POST /ops/alerts`, which counts it; the watch reads the
counts from `GET /ops/feedback` and opens an issue per alert key. The setup is the owner's, step
by step, in [`deploy/observe/README.md`](../../deploy/observe/README.md).

| Alert | Every | Fires when | Issue |
|---|---|---|---|
| `heartbeat` | 15 min | always: it proves the alerts reach the app | none; the watch opens one when the heartbeat is older than 45 min |
| `no-data` | 30 min | no span of the service in the last 30 minutes | `observe:no-data` |
| `slow-request` | 30 min | the p95 of request time is over `request_p95_seconds` of `deploy/service.yaml` | `observe:slow-request` |
| `model-errors` | 15 min | more than 3 model calls with an error | `observe:model-errors` |

## What is sent

Only fields from a fixed list, checked in the app before anything leaves it
(`backend/src/app/core/telemetry.py`; the rules are in `data-rules.md`):

- **Traces:** one span per request and one per model call. A span holds the route template
  (the route as written in the code, never the path as typed), the method, the status code,
  the time taken, the release, a random request ID, the model's role (`fast` or `coding`, never
  a model name), token counts, and an error's type and place.
- **Metrics:** request counts and times, with the same few labels.
- **Logs:** the app's own log lines with fixed event names and the same fields.
- **The resource:** the service name, the release and the environment (`production`).

## What is never sent

- request or answer text, a query string, a path value, a header or a cookie;
- an exception message or its stack text (both can carry what a user typed); only its type;
- a client address, or anything about a person;
- a model's name, its address, or the text sent to it.

To check it on your host, send a test request holding a marker word (for example
`zz-mark-<date>`), then search that word in each stream in the web page: the count must be 0
(`deploy/observe/README.md`, "Counting rows").

## Seeing it: the tunnel

OpenObserve listens only on the host's loopback (`127.0.0.1:5080`); nothing outside the host
reaches it. From your own machine:

```sh
ssh -L 5080:127.0.0.1:5080 <your host>
```

then open `http://localhost:5080` and log in as root. Close the ssh session to close the tunnel.

**A risk to know: the SSRF checks are off.** OpenObserve v1.1.0 refuses an alert webhook to a
private address, and its only alert destination is the app at a private address. So
`deploy/observe/compose.yaml` sets `ZO_SKIP_SSRF_CHECKS: "true"`. With it set, anyone with an OpenObserve login (every login is an admin in
v1.1.0, the ingest user too) can make it call any private address it reaches. Keep the port on
loopback, the logins in `-rw-------` files, and add no other destination.

## When to add a collector

The app sends straight to OpenObserve: one service on one host, sending to one store on the
same host, needs no collector in between. Add an OpenTelemetry collector, and change only
`OTEL_EXPORTER_OTLP_ENDPOINT` to point at it, when one of these holds:

1. The project has several services, and you want one place that receives from all of them.
2. The data must go to a second store as well (another tool, or a provider).
3. The store is across a network from the app, so sending needs retries and a buffer.
4. The ingest credential must stay out of the app: the collector holds it, the app holds none.

## History longer than 30 days

OpenObserve keeps 30 days on the host's disk, and its data is not backed up: the setup is
rebuilt with `up -d` and `apply.py`. A project that needs the history keeps it on its own:
point OpenObserve at object storage (its S3-compatible settings), or back up the volume
`<service>-observe-data` with the host's own backup.

## Turning it off

- **Send nothing:** set `OTEL_EXPORTER_OTLP_ENDPOINT=` (empty) in the app's settings. The app
  starts no exporter; the change counts from the next release.
- **No OpenObserve at all:** set `observe: "off"` in `deploy/service.yaml`, so the watch does
  not expect a heartbeat, and stop the project (`deploy/observe/README.md`, step 2's undo).
  Never `down -v` unless you mean to delete its data.
