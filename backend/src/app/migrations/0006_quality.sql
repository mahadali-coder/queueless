-- Better data. A report keeps a weight (2 for a trusted reporter, never who) and an optional wait in
-- minutes; an account keeps the hash of its recovery code.
ALTER TABLE reports ADD COLUMN weight INTEGER NOT NULL DEFAULT 1;
ALTER TABLE reports ADD COLUMN wait_minutes INTEGER;
ALTER TABLE users ADD COLUMN recovery_hash TEXT;
