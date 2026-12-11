# Telemetry

The backend sends traces, metrics and logs to OpenObserve, with no request text. The app never waits for OpenObserve. Code: `backend/src/app/core/telemetry.py` and `backend/src/app/core/telemetry_filter.py`. The data rules are in `docs/guides/data-rules.md`.

## Acceptance points

- [ ] TEL-1: With an empty `OTEL_EXPORTER_OTLP_ENDPOINT` (or only spaces) the telemetry is off: nothing is started, not even a thread.
- [ ] TEL-2: The settings default to off: no endpoint, the service and the stream `app`, no ingest user and no password. A stream or service name that is not a short plain name stops the start with the setting's name.
- [ ] TEL-3: The endpoint in `.env.example` is `http://openobserve:5080/api/default`, and with it the app sends traces and logs.
- [ ] TEL-4: With an endpoint that refuses, the app starts in under 2 seconds and the health routes answer as usual.
- [ ] TEL-5: An endpoint that refuses or never answers does not slow the requests down.
- [ ] TEL-6: The shutdown gives up after 2 seconds when the endpoint hangs.
- [ ] TEL-7: An export failure is written to the log at most once in 10 minutes, without its text. The messages of the telemetry library are never exported, and this rule stays after a shutdown.
- [ ] TEL-8: The exporter ignores the OTLP header and proxy settings of the environment, and does not follow a redirect.
- [ ] TEL-9: No request text leaves: no body, cookie, user agent, referer, query or raw path, no model prompt, and no message of an exception or a model error.
- [ ] TEL-10: The span of a request is named `<METHOD> <route template>`, or `<METHOD> unmatched` when no route matched.
- [ ] TEL-11: Only the keys of the allow-list leave, each value checked by its type. The resource has only `service.name`, `service.version` and `deployment.environment`.
- [ ] TEL-12: Traces and logs carry the OpenObserve stream header and a Basic credential; metrics carry no stream header.
- [ ] TEL-13: The request time, the model call time and the model tokens each leave as one metric stream, and no metric outside the app's instruments leaves. The request time keeps the name of the locked instrumentation version.
- [ ] TEL-14: A model call goes in `model_span(role, use)`. The role is `fast`, `coding` or `unknown`, never a model name; a use that is not a short word becomes `unknown` before it is recorded. With the telemetry off it does nothing.
- [ ] TEL-15: A log record leaves with a fixed body (its event name) and no other text. Every log event in the backend's code is on the allow-list.
- [ ] TEL-16: A trace context sent by the caller (`traceparent`, `tracestate`, `baggage`) is not trusted, and the app reads and writes no trace context.
- [ ] TEL-17: No exemplars leave.
- [ ] TEL-18: Every route of the app has a known route template.
- [ ] TEL-19: The settings never show the ingest password or the two ops tokens.
- [ ] TEL-20: Making the API description starts no telemetry.
- [ ] TEL-21: Header capture settings in the environment put no header on a span, and the environment is as it was once the instrumentation is set up. Two starts at the same time do not mix up the environment.
- [ ] TEL-22: An unhandled error is counted in the metric `app.errors` with its error type and its place (`<METHOD> <route template>`), never its message.
