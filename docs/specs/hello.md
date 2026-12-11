# The example module: hello

The example module shows the shape of a module in both halves of the starter. `make remove-example` and `make new-project` delete this spec with the module. See `examples/hello/README.md`.

## Acceptance points

- [ ] HELLO-1: `GET /hello?name=Ada` answers `{"message": "Hello, Ada!"}`; with no name it answers `Hello, world!`.
- [ ] HELLO-2: A name over 80 characters is refused with 422.
- [ ] HELLO-3: For any name up to 80 characters the greeting is one line that starts with `Hello, ` and ends with `!`, without the outer spaces of the name. A name of only spaces greets the world.
- [ ] HELLO-4: The API description names `/hello`.
- [ ] HELLO-5: The name sent to `/hello` never leaves in the telemetry, and the span is `GET /hello`.
- [ ] HELLO-6: The page `/hello` shows the heading `Hello` and `Asking for a greeting…`, then the greeting of the backend.
- [ ] HELLO-7: The page asks `/api/hello` and sends no name.
- [ ] HELLO-8: When the backend cannot be reached (a refused call, an error answer, or no answer within 5 seconds), the page shows `The backend cannot be reached.` as an alert. An answer with no message text shows `The backend answered with nothing.` as an alert.
- [ ] HELLO-9: A page closed before the answer comes shows nothing and does not fail.
