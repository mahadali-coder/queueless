# QueueLess: campus queues

Students of Özyeğin University (Çekmeköy campus, Istanbul) see how busy campus places are right now, report what they see in one tap, and find the least busy place. Code: the module `queues`: `backend/src/app/modules/queues/`, `backend/src/app/migrations/0004_queues.sql`, `frontend/app/(queues)/queues/page.tsx` and `frontend/components/queues/`.

## How it works

- A **location** is a place on campus. It has a **kind**: `queue` (people wait in a line: dining, markets, services, shuttle) or `crowd` (people share a space: library, sports). The kind decides the words, never the number.
- A **report** is one tap: a **level** from 1 to 4 for one location. It holds the location, the level and the backend's time. It holds no name, no account, no device identifier and no free text.
- The **status** of a location is the average level of its reports from the last 30 minutes, rounded half up to 1 to 4. With no report in that time, a location has no status ("No recent reports").
- The **least busy** place is the location with the lowest average among those that have a recent report. A place nobody reported on is never recommended, so a closed place (a mini market at night, the post office outside Thursday 10:00 to 12:00) is not suggested.

| Level | `queue` kind | `crowd` kind |
|---|---|---|
| 1 | No line | Plenty of space |
| 2 | Short | Some space |
| 3 | Long | Busy |
| 4 | Very long | Full |

Categories: `dining`, `markets`, `study`, `sports`, `services`, `shuttle`.

## Seed locations

Written by the migration, in this order. Names marked (unconfirmed) were not found on an official university page: a person checks them on campus (QUEUE-21). `building` and `note` may be empty. Sources: the university's pages on dormitory services, on-campus businesses, sports facilities and the library; the shuttle site.

| Name | Category | Kind | Building | Note | More info |
|---|---|---|---|---|---|
| Main dining hall (unconfirmed name and building) | dining | queue | | Usually very busy Mon–Fri 12:00–13:00 (long lines) | |
| Student Center café (unconfirmed) | dining | queue | Student Center | | |
| Dorm 2 cafés | dining | queue | Dorm 2 | Cafe 24, Her Zamanki Yer Cafe | |
| Dorm 4-5 food outlets | dining | queue | Dorm 4-5 | Pizza Hot Slice, Kumpir House, Dane Yayık, Juja | |
| Dorm 6 food outlets | dining | queue | Dorm 6 | 7 Hill Fries, Unique Cafe, Pita | |
| Şok Market | markets | queue | Student Center, floor -3 | | |
| Dorm 4-5 mini market | markets | queue | Dorm 4-5 | Open 16:00–04:00 | |
| Dorm 6 mini market | markets | queue | Dorm 6 | Open 16:00–04:00 | |
| Library | study | crowd | Student Center | Hours change by season; a 24/7 study area exists | library opening hours page |
| Fitness and cardio area | sports | crowd | Sports Center | | |
| Swimming pool (semi-Olympic, indoor) | sports | crowd | Sports Center | | |
| Indoor sports hall and courts | sports | crowd | Sports Center | | |
| Dorm 4-5 fitness studio | sports | crowd | Dorm 4-5 | | |
| Post office (PTT) | services | queue | Student Center, floor -2 | Open Thursdays 10:00–12:00 only | |
| Bookstore (Kitabevi) (unconfirmed building) | services | queue | | | |
| Shuttle to Çekmeköy Metro | shuttle | queue | Campus shuttle stop (unconfirmed) | | shuttle site, route 27 |
| Shuttle to Kadıköy | shuttle | queue | Campus shuttle stop (unconfirmed) | | shuttle site, route 6 |
| Shuttle to Bostancı | shuttle | queue | Campus shuttle stop (unconfirmed) | | shuttle site, route 4 |
| Shuttle to Ataşehir | shuttle | queue | Campus shuttle stop (unconfirmed) | | shuttle site, route 13 |
| Shuttle to Taşdelen | shuttle | queue | Campus shuttle stop (unconfirmed) | | shuttle site, route 8 |

The links: `https://library.ozyegin.edu.tr/en/opening-hours` and `https://shuttle.ozyegin.edu.tr/detail.php?lang=en&route_id=<n>`. QueueLess does not copy shuttle times: they change each semester, so the card links to the official page.

## Not in this version

No accounts, no free-text notes, no limit on how often one person reports, no opening-hours logic, no copy of the shuttle timetable, no Turkish version of the interface, no change to the home page `/` (the app is at `/queues`). Wait times in minutes and a hint for known busy hours are later work.

## Acceptance points

- [ ] QUEUE-1: After a fresh start the database holds the 20 locations of "Seed locations", in that order, each with its category and kind, and the notes, buildings and links of that table.
- [ ] QUEUE-2: `GET /queues/locations` answers the locations in that order. Each has `id`, `name`, `category`, `kind`, `building`, `note`, `info_url`, `level` (1 to 4, or `null`), `report_count` and `last_report_at` (or `null`).
- [ ] QUEUE-3: Only reports from the last 30 minutes count. `level` is their average rounded half up (2.5 gives 3); with none, `level` and `last_report_at` are `null` and `report_count` is 0.
- [ ] QUEUE-4: `GET /queues/locations?category=<category>` answers only that category's locations. A category outside the six is refused with 422.
- [ ] QUEUE-5: `POST /queues/locations/{id}/reports` with `{"level": n}` for n from 1 to 4 stores the report with the backend's time and answers 201 with that location's updated status, in the shape of QUEUE-2.
- [ ] QUEUE-6: A level that is not a whole number from 1 to 4, or a body with another field, is refused with 422 and nothing is stored.
- [ ] QUEUE-7: A report for a location that does not exist is refused with 404 and nothing is stored.
- [ ] QUEUE-8: A stored report has only the location, the level and the time: the table `reports` has no other column.
- [ ] QUEUE-9: `GET /queues/least-busy` answers `{"location": <status>}` for the location with the lowest recent average (not rounded). A tie goes to the location with more recent reports, then to the lower id.
- [ ] QUEUE-10: `GET /queues/least-busy` never answers a location with no recent report, and answers `{"location": null}` when none has one. With `?category=<category>` it looks only in that category (an unknown one is refused with 422).
- [ ] QUEUE-11: The API description names `/queues/locations`, `/queues/locations/{id}/reports` and `/queues/least-busy`.
- [ ] QUEUE-12: The page `/queues` shows the heading `QueueLess` and `Loading locations…`, then one card for each location with its name, building and note.
- [ ] QUEUE-13: A card shows the location's status in the words of its kind (table above), or `No recent reports`; it also shows how many reports and how long ago the last one came (`3 reports, 4 min ago`).
- [ ] QUEUE-14: A card has four buttons with the words of its kind. Pressing one sends the report to `/api/queues/locations/{id}/reports`, the buttons of that card are disabled until the answer comes, and then the card shows the updated status without reloading the page.
- [ ] QUEUE-15: A banner `Least busy now` shows the name and status of the answer of `/api/queues/least-busy` (with the chosen category, if any). When there is none, it says `No recent reports yet. Be the first to report.`
- [ ] QUEUE-16: A row of buttons `All`, `Dining`, `Markets`, `Study`, `Sports`, `Services`, `Shuttle` limits the cards and the banner to that category; `All` is the start.
- [ ] QUEUE-17: The page asks the backend again every 30 seconds, and after each report. A page closed before an answer comes shows nothing and does not fail.
- [ ] QUEUE-18: When the backend cannot be reached (a refused call, an error answer, or no answer within 5 seconds), the page shows `The backend cannot be reached.` as an alert. When a report fails, it shows `Could not send your report. Try again.` as an alert and the card keeps its earlier status.
- [ ] QUEUE-19: A card with an `info_url` shows a link `More info` that opens that address in a new tab with `rel="noopener noreferrer"`.
- [ ] QUEUE-20 (manual): At a phone width of 375 px the cards are one column, the report buttons are at least 44 px high, and nothing needs sideways scrolling.
- [ ] QUEUE-21 (manual): Before the demo a person checks the seed locations marked (unconfirmed) on campus and corrects their names, buildings and notes. Migrations only add and never change an applied file, so the correction goes in the seed before the first run on the demo machine, or after it in a new file whose first line is `-- contract: <reason>`.
