-- Counts of unhandled errors, by key (error type, method, route template). No message, no request text.
CREATE TABLE IF NOT EXISTS app_errors (key TEXT PRIMARY KEY, count INTEGER NOT NULL, first_at TEXT NOT NULL, last_at TEXT NOT NULL, release TEXT NOT NULL);
