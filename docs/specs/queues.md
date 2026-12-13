# QueueLess: campus queues

Students of Özyeğin University (Çekmeköy campus, Istanbul) see how busy campus places are right now, sign in, report what they see in one tap, earn points for it, and find the least busy place. Code: the module `queues`: `backend/src/app/modules/queues/`, `backend/src/app/migrations/0004_queues.sql`, `frontend/app/(queues)/queues/page.tsx` and `frontend/components/queues/`.

## How it works

- A **location** is a place on campus. It has a **kind**: `queue` (people wait in a line: dining, markets, services, shuttle) or `crowd` (people share a space: library, sports). The kind decides the words, never the number.
- A **report** is one tap: a **level** from 1 to 4 for one location. It holds the location, the level and the backend's time. It holds no name, no account, no device identifier and no free text: the row of `reports` has no user. A signed-in user's **contribution** (the user, the place, its category, the points and the time) is kept apart, for the points, the badges and the 5-minute limit, and it holds no level. The `reports` table has no field for who sent a report, but someone who holds the whole database could still match a report to a contribution by place and time: the points and the reports are kept apart in the product, not hidden from the person who runs the server.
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

## More than a list

- **Trend.** A place also says if it is getting busier or quieter: the average of the last 10 minutes against the 20 minutes before.
- **Typical day.** For each place, the average level of each hour of the day (Istanbul time) over the last 28 days, so a student sees "usually busy now" and the best hour to go. The history is the reports people sent; QueueLess invents none.
- **Next shuttle.** The shuttle cards show the next departure, read from the university's shuttle site (`shuttle.ozyegin.edu.tr`) by the backend, kept for 10 minutes. The backend sends that site nothing about a person.
- **Demo.** `python -m app.modules.queues.demo` fills the database with simulated reports, a week of them and a live trickle, so a demo is not an empty page. The shapes of its days are made up (only the dining hall's 12:00 to 13:00 rush comes from the students), the command runs only when someone runs it, and deleting `data/app.db` removes everything it wrote.
- **Turkish and English.** A button switches the whole page; the choice is kept in the browser. Names, buildings and notes of places stay as written.
- **Accounts and points.** A student signs up with a nickname and a password (no email, no real name). Reports need an account. Each report earns points, a streak and badges grow, levels go from Newcomer to Legend, and a leaderboard shows the best of the week.
- **Pulse, insights and tips.** A campus pulse shows how busy each category is now; an insights page shows when each category is busiest and quietest; a card gives a short tip and can be shared.
- **Better data.** A report from a Queue Hero or a Legend counts double, a card says when its reports are few (`Low confidence`) or disagree (`Mixed reports`), and a report can say how many minutes the wait was.
- **Dark mode and a way back in.** The colours follow the device's dark setting, with a button to choose; a recovery code, shown once at sign up, lets someone who forgot the password set a new one.
- **A goal, a history and a page for each place.** Reporting 3 different places in a day earns a bonus; the profile shows the goal and the last 10 reports; each place has a page of its own that can be shared; places can be searched and sorted; an About page explains the points and the privacy.
- **A home of its own.** The university's logo, a menu (Places, Insights, Leaderboard, Profile), a footer with links, and an app icon so it can be added to a phone's home screen. A star watches a place; when a watched place turns quiet, the page says so (kept in the browser).

## Not in this version

No email check (a nickname proves nothing about who someone is), no password reset, no free-text notes, no opening-hours logic. Wait times in minutes and phone notifications when the page is closed are later work.

## Acceptance points

- [ ] QUEUE-1: After a fresh start the database holds the 20 locations of "Seed locations", in that order, each with its category and kind, and the notes, buildings and links of that table.
- [ ] QUEUE-2: `GET /queues/locations` answers the locations in that order. Each has `id`, `name`, `category`, `kind`, `building`, `note`, `info_url`, `level` (1 to 4, or `null`), `report_count` and `last_report_at` (or `null`).
- [ ] QUEUE-3: Only reports from the last 30 minutes count. `level` is their average rounded half up (2.5 gives 3); with none, `level` and `last_report_at` are `null` and `report_count` is 0.
- [ ] QUEUE-4: `GET /queues/locations?category=<category>` answers only that category's locations. A category outside the six is refused with 422.
- [ ] QUEUE-5: `POST /queues/locations/{id}/reports` with `{"level": n}` for n from 1 to 4, from a signed-in user, stores the report with the backend's time and answers 201 with `{"location", "earned", "profile"}`: the location's updated status (the shape of QUEUE-2), the points earned and why (QUEUE-42), and the user's profile (QUEUE-38).
- [ ] QUEUE-6: A level that is not a whole number from 1 to 4, or a body with another field, is refused with 422 and nothing is stored.
- [ ] QUEUE-7: A report for a location that does not exist is refused with 404 and nothing is stored.
- [ ] QUEUE-8: A stored report has only the location, the level, the time, a weight (QUEUE-73) and an optional wait in minutes (QUEUE-75): the table `reports` has no other column, and none names a user or a device.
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
- [ ] QUEUE-22: Each status of QUEUE-2 also has `trend`: `busier` when the average of the last 10 minutes is at least 0.5 above the average of the 20 minutes before, `quieter` when it is at least 0.5 below, else `steady`; `null` when either part has no report.
- [ ] QUEUE-23: `GET /queues/locations/{id}/pattern` answers `{"location_id", "now_hour", "hours"}`: `now_hour` is the hour in Istanbul (UTC+3), and `hours` has 24 items `{"hour", "average", "report_count"}` with the average level of the last 28 days' reports in that Istanbul hour, rounded to 2 decimals, or `null` with no report. An unknown location is refused with 404.
- [ ] QUEUE-24: `GET /queues/next-shuttles` answers one item `{"location_id", "next", "minutes"}` for each shuttle place: the next departure `HH:MM` and the whole minutes to it, from the official site's schedule for today in Istanbul (Monday to Friday: weekdays, Saturday and Sunday: weekend). A time before 03:00 counts as after midnight when it is 12:00 or later. With no more departure today, or when the site cannot be read within 3 seconds, both are `null`. The answer for a route is kept for 10 minutes (a failed read, 1 minute).
- [ ] QUEUE-25: `python -m app.modules.queues.demo` writes simulated reports and eight simulated nicknames (that nobody can sign in as, and that never take over a real account) through the service (the last 7 days, and the last 30 minutes) with `--seed` making them repeatable; the dining hall is busier at 12:30 than at 15:00. Nothing writes them unless the command is run. With `--live` it adds one report every 5 seconds until stopped.
- [ ] QUEUE-26: A card shows its level as a bar of 4 segments (`role="meter"`, 1 to 4, named for the place) and a colour that follows the level; with no level the bar is empty.
- [ ] QUEUE-27: The `Least busy now` banner is a large card with the place's name, building, status words, bar and trend, in the colour of its level.
- [ ] QUEUE-28: A card with a trend shows `Getting busier`, `Getting quieter` or `Steady`; with no trend, nothing.
- [ ] QUEUE-29: A card has a `Typical day` button that asks for the place's pattern and shows 24 bars, the current hour marked; it says `Usually busy now` when that hour averages 2.5 or more, `Usually quiet now` at 1.5 or less (both only with at least 3 reports in that hour), and `Best time: HH:00` for the hour with the lowest average among hours with at least 3 reports.
- [ ] QUEUE-30: A shuttle card shows `Next shuttle HH:MM (in N min)`, or `No shuttle time available` when the answer has none; when the call fails it shows nothing.
- [ ] QUEUE-31: A button switches the page between English and Turkish: every fixed text of the page, the level words, the categories and the alerts. The choice is kept in the browser and used at the next visit.
- [ ] QUEUE-32: The header shows a signed-in user's nickname, level, points and streak, linked to `/queues/profile`; a signed-out visitor sees `Sign in` and `Sign up` links instead.
- [ ] QUEUE-33: A star on a card watches or stops watching its place, kept in the browser. Watched places are listed above the others; when a watched place's level changes to 1 or 2 from higher or from none, the page says `<name> is now quiet` as a status message.
- [ ] QUEUE-34 (manual): The page looks good to a person: the four colours can be told apart, text is readable on them, and the demo shows a living campus.
- [ ] QUEUE-35: `POST /queues/auth/signup` with `{"username", "password"}` makes an account, signs the user in and answers 201 with `{"profile", "recovery_code"}`: the profile (QUEUE-38) and a recovery code (QUEUE-78), shown only this once. A username is 3 to 20 letters, digits, `_` or `-`; a password is 8 to 72 characters; anything else is refused with 422. A username that exists, in any letter case, is refused with 409. No email, name or other detail is asked.
- [ ] QUEUE-36: The password is kept only as a salted scrypt hash, never as written; a session is a random token kept only as its SHA-256, and travels as the cookie `queueless_session` (HttpOnly, SameSite=Lax, set through `set_cookie`) for 30 days.
- [ ] QUEUE-37: `POST /queues/auth/login` signs in with 200 and the profile; an unknown username and a wrong password both give 401 with the same text. After 5 failed attempts for a username (known or not) within 15 minutes, further attempts for it are refused with 429 until the 15 minutes pass. An attempt counts from the moment it starts, so attempts sent at the same time cannot get past the limit, and no more than 4 passwords are hashed at once.
- [ ] QUEUE-38: `GET /queues/auth/me` answers the signed-in user's profile `{"username", "points", "level", "next_level", "points_to_next", "streak", "reports", "badges"}`, or 401; `POST /queues/auth/logout` answers 204, ends the session and clears the cookie, but only when the request carries the header `X-QueueLess: 1` (a page of another site cannot send it); without it the answer is 403 and the session stays.
- [ ] QUEUE-39: A report without a valid session is refused with 401 and nothing is stored. A location that does not exist is still 404 for a signed-in user.
- [ ] QUEUE-40: A user can report the same place once in 5 minutes. A sooner report is refused with 429 and a `Retry-After` of the seconds left, and nothing is stored and no point is given. One user can also send at most 12 reports in an hour, over all places; the 13th is refused the same way, with the seconds until the oldest of the 12 is an hour old. Reports sent at the same time by one user are stored once and refused with 429, never with an error.
- [ ] QUEUE-41: Accounts keep the least: `users` has only `id`, `username`, `username_key`, `password_hash`, `created_at`, `recovery_hash`; `contributions` only `id`, `user_id`, `location_id`, `category`, `points`, `scout`, `created_at`. No log line or telemetry holds a username or a password, and no answer repeats a password: a refused body (422) names the field and the rule only. Failed attempts older than 15 minutes are removed.
- [ ] QUEUE-42: A report earns 10 points, 5 more when the place had no report in the 30 minutes before (`scout`), and 5 more for the user's first report of the day in Istanbul (`first_of_day`). The answer lists the reasons (`report`, `scout`, `first_of_day`, `daily_goal`) and the total.
- [ ] QUEUE-43: The level follows the total points: `newcomer` from 0, `helper` from 50, `regular` from 150, `hero` from 400, `legend` from 1000; the profile also gives `next_level` and `points_to_next` (both `null` at `legend`).
- [ ] QUEUE-44: `streak` is the number of days in a row, in Istanbul time, with at least one report, ending today or yesterday; 0 otherwise.
- [ ] QUEUE-45: `badges` lists these eight, each with `earned`: `first_report` (1 report), `scout` (5 scout bonuses), `early_bird` (a report before 09:00 Istanbul), `lunch_rush` (a report at a dining place on a weekday from 12:00 to 12:59), `explorer` (reports in all six categories), `streak_3` and `streak_7` (a streak of that many days at any time), `reports_50` (50 reports).
- [ ] QUEUE-46: `GET /queues/leaderboard?period=week|all` answers up to 10 entries `{"rank", "username", "level", "points"}` by points (this Istanbul week from Monday 00:00, or all time), ties by username; `period` is `week` unless it says `all`, and any other value is refused with 422. Users with no points in the period are left out.
- [ ] QUEUE-47: `GET /queues/insights` answers one item for each of the six categories, in the order of QUEUE-4, `{"category", "hours", "busiest_hour", "quietest_hour"}`: `hours` is the 24 hours of QUEUE-23 for the whole category over the last 28 days; the busiest and the quietest hour are the highest and the lowest average among hours with at least 3 reports (the earlier hour on a tie), or `null`.
- [ ] QUEUE-48: A campus pulse above the places shows the average level of the places that have one (words of the `queue` kind), how many of the places have a recent report, and a tile for each category with its level colour and the count of its places that report.
- [ ] QUEUE-49: Every page has the same header and footer. The header links `Places` (`/queues`), `Insights` (`/queues/insights`), `Leaderboard` (`/queues/leaderboard`) and the profile or `Sign in` (`/queues/profile`, `/queues/login`). The footer links the university (`https://www.ozyegin.edu.tr`), the library hours, the shuttle hours (`https://shuttle.ozyegin.edu.tr/?lang=en`) and the page `/status`. Every link to a page of the app reaches a page that exists; every other link opens in a new tab with `rel="noopener noreferrer"`.
- [ ] QUEUE-50: The header shows the university's logo (`/ozu-logo.png`, alternative text `Özyeğin University`) linked to `https://www.ozyegin.edu.tr`, beside the name `QueueLess`.
- [ ] QUEUE-51: `/queues/signup` and `/queues/login` are forms with a nickname and a password; they say what is wrong in the language of the page (a taken name, a wrong password, too many attempts, a short password), and after success go to `/queues`. The signup form says the rules, asks for no real name or email, and says that the nickname is shown on the leaderboard.
- [ ] QUEUE-52: A signed-out visitor who taps a report button sends nothing and sees `Sign in to report` with links to `/queues/login` and `/queues/signup`.
- [ ] QUEUE-53: After a report, a message says the points earned and why (`+15 points: report, scout bonus`), and the header shows the new points; a refused report (the 5-minute limit) says how long to wait.
- [ ] QUEUE-54: `/queues/profile` shows the level, a progress bar to the next level, the points, the streak, the reports sent, and all eight badges (earned ones marked), with a `Sign out` button; signed out, it links to `/queues/login`. When signing out fails, the page says so and stays signed in.
- [ ] QUEUE-55: `/queues/leaderboard` shows `This week` and `All time` and the entries of QUEUE-46, with the row of the signed-in user marked.
- [ ] QUEUE-56: `/queues/insights` shows, for each category, the 24-hour chart, its busiest and quietest hour in words, and a short advice such as `Quietest around 15:00`.
- [ ] QUEUE-57: A card with a level shows a tip: level 1 or 2 and getting busier gives `Go now: it is getting busier`; level 3 or 4 and getting quieter gives `Worth waiting: it is getting quieter`; level 3 or 4 otherwise gives `Busy: try a quieter place`; nothing else gives a tip.
- [ ] QUEUE-58: A `Share` button on a card shares `<name>: <status> now, on QueueLess` with its address, through the device's share sheet when there is one, else by copying the text and saying `Copied`.
- [ ] QUEUE-59: `/` sends the visitor to `/queues`; the old home page, with the backend's status, is `/status`.
- [ ] QUEUE-60: A web app manifest named `QueueLess` (start address `/queues`, the university's colours, an icon) lets a phone add the app to its home screen.
- [ ] QUEUE-61 (manual): The pages look clean and professional on a phone and on a laptop, in both languages, and the logo is readable on its background.
- [ ] QUEUE-62 (manual): A person clicks each external link (the university, the library hours, the shuttle hours, each shuttle route page) and each opens the right page. The library site refuses requests from programs, so a program cannot check that link.
- [ ] QUEUE-63: A user who reports a third different place on one Istanbul day earns 10 more points on that report (`daily_goal`), once a day; a repeated place does not count again. The profile also has `today_places` (the different places reported today) and `daily_goal` (3).
- [ ] QUEUE-64: `GET /queues/auth/history` answers the signed-in user's last 10 contributions, newest first, as `{"location_id", "name", "category", "points", "created_at"}` (never the level), or 401.
- [ ] QUEUE-65: A search box on the places page keeps the places whose name, building or note contain the text, ignoring letter case and accents (`cafe` finds `café`, `sok` finds `Şok`); with none left it says `No place matches`. A choice `Default` or `Least busy first` orders the places; with the second, places without a level come last and ties keep their order. Watched places stay first.
- [ ] QUEUE-66: The name of a card links to `/queues/place/<id>`. That page shows the card of the place with its typical day open, its shuttle time and the report buttons, a link back to the places, and `Place not found` for an id that is not a place. A shared place links to its own page.
- [ ] QUEUE-67: `/queues/about` explains what QueueLess is, how to report, the points, the levels and the badges, what is stored and what is not, and where the information comes from, with links to the official pages; the footer links it.
- [ ] QUEUE-68: The profile shows `Today: n of 3 places` with a bar and the last reports (the place, the points and how long ago); the message after a report names the daily goal when it was reached.
- [ ] QUEUE-69: A `Refresh` button on the places page asks again at once, and `Updated HH:MM` (Istanbul time) shows when the answer came.
- [ ] QUEUE-70: The first thing a keyboard reaches on any page is a link `Skip to content` that leads to the main part of the page; links and buttons show a clear outline when focused.
- [ ] QUEUE-71: When the session check fails (the network, not a 401), the header shows neither `Sign in` nor the profile, and the page asks again every 15 seconds until it knows.
- [ ] QUEUE-72: The nickname field allows at most 20 characters and the password field at most 72, and both point to the rules text.
- [ ] QUEUE-73: A report from a user whose level is `hero` or `legend` when it is sent, and whose account is at least 7 days old, is stored with weight 2, any other report with weight 1 (the weight names no one). The level of a status, its trend and the least busy place use the weighted average (the sum of level times weight over the sum of weights, rounded half up as in QUEUE-3); `report_count` still counts reports.
- [ ] QUEUE-74: A status has `confidence`: `none` with no recent report, `low` with exactly one, `mixed` with two or more whose lowest and highest level are 2 or more apart, and `good` otherwise. A card says `Low confidence` or `Mixed reports` for the first two and nothing for the others.
- [ ] QUEUE-75: A report may carry `wait_minutes`, a whole number from 0 to 180 (anything else is refused with 422). A status has `wait_minutes`: the median of the recent reports that carry one, rounded half up, or `null` with none.
- [ ] QUEUE-76: A `queue` card offers an optional choice of `5`, `10`, `15`, `20` or `30` minutes (a toggle; none is chosen at first); the choice is sent with the next report of that card and then cleared. A card with `wait_minutes` says `About n min wait`.
- [ ] QUEUE-77: The colours follow the device's dark setting; a button in the header switches between light and dark, remembered in the browser. Text and bars stay readable in both.
- [ ] QUEUE-78: A sign up (and a recovery) gives a recovery code of 20 hexadecimal characters in groups of 4 (`ab12-cd34-...`), kept only as its SHA-256. `POST /queues/auth/recover` with `{"username", "recovery_code", "new_password"}` (the code in any letter case, with or without the dashes) sets the new password, ends every session of that user, signs in, and answers 200 with `{"profile", "recovery_code"}` carrying a new code; the old code no longer works. A wrong code and an unknown name both give 401 with the same text. Attempts to recover count with the failed sign ins of QUEUE-37, in the same limit of 5.
- [ ] QUEUE-79: After a sign up the page shows the recovery code, says to keep it, and goes to `/queues` only when the person presses `Continue`. `/queues/recover` is a form (nickname, recovery code, new password) linked from the sign in page; after success it shows the new code the same way.
- [ ] QUEUE-80 (manual): A person has hosted the app (`docs/hosting.md`), signed up on the live address, reported a place and seen it on the leaderboard.
