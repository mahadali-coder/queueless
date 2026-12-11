# Data rules

> **Status: approved by the project owner on 2026-10-07.** In force.

These rules say what data the factory may keep, where, for how long, and what may leave our machines. They apply to people and to agents.

## Classes of data

| Class | Examples | Where it may go |
|---|---|---|
| Public | Code and docs of this repository once released | Anywhere |
| Internal | Specs, plans, progress record, numbers, error details | Our repositories, our machines, and a model provider as the table below allows |
| Secret | Keys, passwords, tokens, private addresses | The `.env` file on one machine, or a secret store. Never a repository |
| Personal | Anything about a real person: names, messages they wrote, health details | Only the system that needs it. Never a log, a task, a recording or a model provider |

If you are not sure which class something is, treat it as the stricter one.

## Never in a log

Factory logs and events hold IDs, counts, times, results and labels. They never hold:

- secret data
- personal data
- the text of a user's message, or of a model's answer to a user
- the full text of a prompt

Before a log leaves a developer's machine, anything that looks like a secret is removed. A person runs `make logs-archive` for this. It keeps only the fields the event format knows, each of its type, and drops a line in which the gate's secret scan finds something; what it drops it counts, and never copies. It keeps known fields; it is not a proof that no secret is left. A secret that looks like a plain label and that the scan does not know can still get through. See `docs/guides/events.md`.

**What an error record holds.** An unhandled error in the backend is counted in the table `app_errors` (`backend/src/app/services/errors.py`, one handler in `main.py`). A row holds the key `error:<ErrorType>:<METHOD> <route template or "unmatched">` (at most 200 characters), a count, the first and last time, and the release. It never holds the error message, a path value, the query, a header or the body, so no personal data reaches it. The answer is a 500 with a fixed body. If the count cannot be written, the key is logged once and the answer does not change.

A cookie is set and cleared only through the helper in `backend/src/app/core/cookies.py`, so every cookie is `HttpOnly`, `SameSite=Lax` and `Secure` unless the setting says otherwise.

## What may be sent to a model provider

| Data | Local model on our machines | Outside model provider |
|---|---|---|
| Code, specs and docs of this project | Yes | Yes |
| Internal data that is not about a person | Yes | Yes |
| Secret data | No | No |
| Personal data | Only in the product that needs it, never while building | No |

What we send to an outside model provider is protected by the provider's terms only. Nothing technical stops its misuse there. So the table above decides what may be sent at all; it is not a list of what is safe once sent.

## Recordings and screenshots

Recordings, screenshots and demos show made-up data only: made-up users and made-up conversations.

## How long we keep things

| What | Kept for | Where |
|---|---|---|
| Factory logs on a developer's machine | 30 days | `.factory/log/`, not committed |
| Archived logs and CI results | 12 months (`ARCHIVE_KEEP_MONTHS`) | The folder in `LOG_ARCHIVE_DIR` (`.factory/config.env`), which the owner names. None is set yet |
| Recordings attached to pull requests | 90 days | CI artifacts |
| Progress record and evidence | For the life of the project | The project's own repository |

## Who can read what

- Anyone who can read the repository can read Internal data in it.
- Archived logs: the project team.
- Secret data: only the people who run the machine that needs it.

## If something goes wrong

If a secret or personal data reaches a repository, a log or a provider: stop, tell the project owner the same day, change the secret, and add a progress entry that says what happened and what rule or check now prevents it.

## Production

The project owner approves this section before any customer use.

- **May leave production:** error kind, place (method and route template), counts and times; free disk bytes; release IDs; health and backup times; alert names and times. To: the watch and GitHub issues.
- **May go to OpenObserve (on the same host), from real traffic:** the allow-list of the telemetry only (`SPAN_KEYS` in `backend/src/app/core/telemetry_filter.py`): timings, token counts, status codes, route templates, error kind and place, the model role (`fast`, `coding` or `unknown`) and a short word for the model use, the release and random request IDs. The service name is `OTEL_SERVICE_NAME` (default `app`); traces and logs go to the stream `OBSERVE_STREAM` (default `app`). Kept 30 days, read only by the owner.
- **How the allow-list holds:** wrapping exporters build a clean copy of every span, log record and metric before it is sent. A key outside the list is dropped, and each value is checked by type; a span name is the method and the route template, or `GET unmatched`. A caller's trace headers (`traceparent`, `tracestate`, `baggage`) are not read, and metrics carry no exemplars. Tests send a marker in the request text, the path, the query and the headers, and search the whole payload for it.
- **Never leaves production, and never goes to OpenObserve:** request and response bodies, model prompts and answers, model names, exception messages, raw paths and query strings, headers and cookies, account emails and names, passwords, IDs of people. Backups stay on the host, mode 600.
- **Telemetry never blocks a request:** queues of 2048 items (dropped when full), a 2 second export timeout, a shutdown that gives up after 2 seconds. When OpenObserve cannot be reached, the app logs one fixed line per 10 minutes and nothing else changes. An empty `OTEL_EXPORTER_OTLP_ENDPOINT` turns the telemetry off.
