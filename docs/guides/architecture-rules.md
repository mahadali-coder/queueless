# Architecture rules

The team's own rules about how the code is put together. The architecture checker reads this file and answers each rule with true or false for a change.

How to write a rule:

- One numbered line per rule.
- Someone who reads only the change can answer it with true or false. Rule 10 is the one exception: it needs a look at the code around the change, and from the change alone the answer is often "cannot decide".
- Say what must not happen and what to do instead.

A rule such as "keep the code clean" cannot be answered, so it does not belong here.

## Rules

1. Code in `backend/` does not import from `frontend/`, and code in `frontend/` does not import from `backend/`. They talk through the API.
2. Scripts in `factory/scripts/` import only the Python standard library, PyYAML, and each other. Reviewer drivers and other adapter files under factory/ai-tools/<tool>/ may also import from factory/scripts/ and from their own folder.
3. No code outside `factory/` reads `.factory/config.env`. Project code has its own settings.
4. A secret is read from the environment at run time. No file in the repository holds one, and no code writes one to a log.
5. A route in backend/src/app/api/ holds no logic: it reads the request, calls a function in services/, and gives the answer.
6. Code in backend/src/app/services/ and models/ does not import from api/, and does not import FastAPI.
7. Only backend/src/app/core/settings.py reads the environment. Only frontend/lib/settings.ts reads process.env.
8. Nobody edits frontend/lib/api/schema.d.ts or backend/openapi.json by hand. make api-client writes them.
9. A module (`backend/src/app/modules/<name>/`, `frontend/app/(<name>)/`, `frontend/components/<name>/`) is imported by nothing outside it, apart from its two lines in `backend/src/app/modules/registry.py` (the import and the entry in the list). A module imports no other module. The backend half is checked by `backend/tests/test_boundaries.py`.
10. A change does not add a function, a component or a helper that does what an existing one already does: it calls the existing one. A finding names the existing one (file and name); without that name there is no finding, and the rule counts as kept.

Add a rule when a review finds the same structural mistake twice. Remove a rule the team no longer follows.

The path of this file is the setting `ARCHITECTURE_RULES` in `.factory/config.env`.
