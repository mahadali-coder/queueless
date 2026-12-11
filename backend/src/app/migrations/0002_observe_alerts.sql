-- A count per alert name from the log tool, with the first and last time (the backend's own).
CREATE TABLE IF NOT EXISTS observe_alerts (name TEXT PRIMARY KEY, count INTEGER NOT NULL, first_at TEXT NOT NULL, last_at TEXT NOT NULL);
