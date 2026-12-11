# Errors

An unhandled error in the backend gives a fixed answer and is counted by a key that holds no request text. Code: `backend/src/app/services/errors.py` and the error handler in `backend/src/app/main.py`. The data rules are in `docs/guides/data-rules.md`.

## Acceptance points

- [ ] ERR-1: An unhandled error answers 500 with the fixed body `{"detail": "Internal Server Error"}`.
- [ ] ERR-2: Each unhandled error is counted in the table `app_errors` by its key, with the count, the first and the last time, and the release.
- [ ] ERR-3: The key is `error:<ErrorType>:<METHOD> <route template>`: the template, never a path value; `unmatched` when no route matched; at most 200 characters.
- [ ] ERR-4: The error message, the query, the body and the headers of the request are in no file of the database and not in the answer.
- [ ] ERR-5: When the count cannot be written, or the database cannot be opened, the answer is still the fixed 500, and `error_not_recorded` is logged with the key only, once per key.
- [ ] ERR-6: The migration `0003_app_errors.sql` is expand only and makes the table with the columns `key`, `count`, `first_at`, `last_at` and `release`.
- [ ] ERR-7: Reading back gives the keys whose last error is at or after a given time, each with its newest release.
