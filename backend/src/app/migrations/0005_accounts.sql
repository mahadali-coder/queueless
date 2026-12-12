-- Accounts, sessions and contributions (the points). A report keeps no user: a contribution holds the
-- user, the place, its category, the points and the time, and no level.
CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT NOT NULL, username_key TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users (id), created_at TEXT NOT NULL, expires_at TEXT NOT NULL);
CREATE INDEX sessions_by_user ON sessions (user_id);
CREATE TABLE contributions (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users (id), location_id INTEGER NOT NULL REFERENCES locations (id), category TEXT NOT NULL, points INTEGER NOT NULL, scout INTEGER NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX contributions_by_user ON contributions (user_id, created_at);
CREATE INDEX contributions_by_time ON contributions (created_at);
CREATE TABLE login_failures (id INTEGER PRIMARY KEY, username_key TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX login_failures_by_name ON login_failures (username_key, created_at);
