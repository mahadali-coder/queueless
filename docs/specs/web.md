# Web

The page `/status` shows whether the backend answers, and the home page `/` sends the visitor to `/queues`. The frontend forwards `/api/` to the backend. Code: `frontend/app/status/page.tsx`, `frontend/app/page.tsx`, `frontend/components/HealthStatus.tsx`, `frontend/lib/` and `frontend/next.config.ts`.

## Acceptance points

- [ ] WEB-1: The page `/status` shows `Checking the backend…` while it asks, then `Backend: <status>` with the status of the backend.
- [ ] WEB-2: When the backend cannot be reached (a refused call, an error answer, a body that is not JSON, or no answer within 5 seconds), the page shows `The backend cannot be reached.` as an alert.
- [ ] WEB-3: When the backend's answer has no status text, the page shows `The backend answered with nothing.` as an alert.
- [ ] WEB-4: The page asks `/api/health`. The frontend forwards a path under `/api/` to the backend with the same name after `/api`.
- [ ] WEB-5: `API_URL` defaults to `http://127.0.0.1:8000`, and an empty value means the default. A value that is not an http or https link stops with the setting's name. Trailing slashes are removed.
- [ ] WEB-6: The build goes to `.next`, unless `NEXT_DIST_DIR` names another folder.
- [ ] WEB-7: The home page `/` sends the visitor to `/queues`.
