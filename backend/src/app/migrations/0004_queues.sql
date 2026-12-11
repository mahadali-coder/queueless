-- QueueLess: the campus places and the anonymous reports about them.
-- A report holds only the place, the level (1 to 4) and the backend's time (UTC).
CREATE TABLE locations (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, category TEXT NOT NULL, kind TEXT NOT NULL, building TEXT, note TEXT, info_url TEXT);
CREATE TABLE reports (id INTEGER PRIMARY KEY, location_id INTEGER NOT NULL REFERENCES locations (id), level INTEGER NOT NULL CHECK (level BETWEEN 1 AND 4), created_at TEXT NOT NULL);
CREATE INDEX reports_by_location ON reports (location_id, created_at);

-- The seed, in the order of docs/specs/queues.md. Marked "unconfirmed" there: ids 1, 2, 15 and 16 to 20.
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Main dining hall', 'dining', 'queue', NULL, 'Usually very busy Mon–Fri 12:00–13:00 (long lines)', NULL);
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Student Center café', 'dining', 'queue', 'Student Center', NULL, NULL);
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Dorm 2 cafés', 'dining', 'queue', 'Dorm 2', 'Cafe 24, Her Zamanki Yer Cafe', NULL);
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Dorm 4-5 food outlets', 'dining', 'queue', 'Dorm 4-5', 'Pizza Hot Slice, Kumpir House, Dane Yayık, Juja', NULL);
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Dorm 6 food outlets', 'dining', 'queue', 'Dorm 6', '7 Hill Fries, Unique Cafe, Pita', NULL);
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Şok Market', 'markets', 'queue', 'Student Center, floor -3', NULL, NULL);
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Dorm 4-5 mini market', 'markets', 'queue', 'Dorm 4-5', 'Open 16:00–04:00', NULL);
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Dorm 6 mini market', 'markets', 'queue', 'Dorm 6', 'Open 16:00–04:00', NULL);
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Library', 'study', 'crowd', 'Student Center', 'Hours change by season; a 24/7 study area exists', 'https://library.ozyegin.edu.tr/en/opening-hours');
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Fitness and cardio area', 'sports', 'crowd', 'Sports Center', NULL, NULL);
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Swimming pool (semi-Olympic, indoor)', 'sports', 'crowd', 'Sports Center', NULL, NULL);
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Indoor sports hall and courts', 'sports', 'crowd', 'Sports Center', NULL, NULL);
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Dorm 4-5 fitness studio', 'sports', 'crowd', 'Dorm 4-5', NULL, NULL);
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Post office (PTT)', 'services', 'queue', 'Student Center, floor -2', 'Open Thursdays 10:00–12:00 only', NULL);
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Bookstore (Kitabevi)', 'services', 'queue', NULL, NULL, NULL);
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Shuttle to Çekmeköy Metro', 'shuttle', 'queue', 'Campus shuttle stop', NULL, 'https://shuttle.ozyegin.edu.tr/detail.php?lang=en&route_id=27');
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Shuttle to Kadıköy', 'shuttle', 'queue', 'Campus shuttle stop', NULL, 'https://shuttle.ozyegin.edu.tr/detail.php?lang=en&route_id=6');
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Shuttle to Bostancı', 'shuttle', 'queue', 'Campus shuttle stop', NULL, 'https://shuttle.ozyegin.edu.tr/detail.php?lang=en&route_id=4');
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Shuttle to Ataşehir', 'shuttle', 'queue', 'Campus shuttle stop', NULL, 'https://shuttle.ozyegin.edu.tr/detail.php?lang=en&route_id=13');
INSERT INTO locations (name, category, kind, building, note, info_url) VALUES ('Shuttle to Taşdelen', 'shuttle', 'queue', 'Campus shuttle stop', NULL, 'https://shuttle.ozyegin.edu.tr/detail.php?lang=en&route_id=8');
