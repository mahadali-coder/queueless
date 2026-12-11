1. Code in `app/api/` does not import from `app/db/`. It calls `app/services/`.
2. Only `app/config.py` reads environment variables.
3. Code in `app/services/` does not print. It returns a value or raises an error.
4. A change does not add a function that does what an existing one already does: it calls the existing one. A finding names the existing one; without that name there is no finding, and the rule counts as kept.
