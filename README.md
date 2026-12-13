# queueless

QueueLess shows Özyeğin University students how busy campus places are right now. Students sign in, report what they see with one tap (a level from 1 to 4), earn points for it, and find the least busy place. The university's logo is in the header; Turkish and English both work.

## Features

**Places and queues**
- 20 campus places in six categories: dining, markets, study (library), sports, services (post office, bookstore) and shuttle stops. Each shows how busy it is now, in the words of its kind: "No line / Short / Long / Very long" for queues, "Plenty of space / Some space / Busy / Full" for shared spaces.
- A colour and a four-segment bar for each level, from green to red; how many reports there are and how long ago the last one came.
- A large "Least busy now" card, and a category filter that narrows both the list and the card.
- A campus pulse: the campus's overall level and a tile for each category.
- A trend for each place (getting busier, getting quieter, steady) and a short tip ("Go now: it is getting busier", "Worth waiting: it is getting quieter").
- A "Typical day" chart for each place (the last 28 days, by hour) with "Usually busy now" and the best time to go.
- The next shuttle for each shuttle stop, read live from the university's shuttle site, with a link to the full times.
- Better data: a report from a Queue Hero or a Legend counts double; a card says `Low confidence` (one report) or `Mixed reports` (they disagree); a report can say how many minutes the wait was, and the card shows the median (`About 12 min wait`).
- Notes where they matter (the dining hall's lunch rush, the post office's Thursday hours) and "More info" links to the official pages.
- A star to watch a place; a watched place is listed first and the page says when it turns quiet.
- Share a place's status (the phone's share sheet, or copy the text).
- Search the places (case and accents do not matter: `cafe` finds `café`) and put the least busy first.
- A page for each place with a link to share (`/queues/place/<id>`): its card, its typical day open, its shuttle time.
- The page refreshes itself every 30 seconds, and a Refresh button shows when it was last updated.

**Accounts and points**
- Sign up with a nickname and a password: no email and no real name. Passwords are kept as salted scrypt hashes; the session is an HttpOnly cookie; a name is locked for 15 minutes after 5 wrong passwords.
- A recovery code, shown once at sign up, lets someone who forgot the password set a new one (there is no email to fall back on).
- Reporting needs an account. One user can report one place once in 5 minutes.
- Points: 10 for a report, +5 for being first at a quiet place (scout), +5 for your first report of the day, +10 for reporting 3 different places in one day (daily goal). At most 12 reports an hour. Levels: Newcomer, Helper (50), Regular (150), Queue Hero (400), Legend (1000).
- A streak of days in a row, eight badges (first report, scout, early bird, lunch rush, explorer, 3-day and 7-day streak, 50 reports) and a profile page with the daily goal and your last 10 reports.
- A leaderboard, for this week and for all time.

**Insights and more**
- An insights page: for each category, the busiest and the quietest hour of the day, with a chart.
- Pages: Places `/queues`, a place `/queues/place/<id>`, About `/queues/about`, Insights `/queues/insights`, Leaderboard `/queues/leaderboard`, Profile `/queues/profile`, Sign in `/queues/login`, Sign up `/queues/signup`, and the backend's status at `/status`. `/` goes to the places.
- An About page that explains the points and the privacy; a skip link and clear focus outlines for keyboards.
- Dark mode: it follows the device's setting, with a button in the header to choose.
- It can be added to a phone's home screen.
- Privacy: a report holds only the place, the level and the time; the points are kept apart and never record the level. No log line holds a nickname or a password.

How busy a place is: the average of the reports of the last 30 minutes. A place with no recent report shows "No recent reports" and is never suggested as the least busy.

**Not verified on campus:** the main dining hall, the Student Center café, the bookstore and the shuttle stops are marked "unconfirmed" in `docs/specs/queues.md` and need a check by a person.

## Run it

- `make dev` starts the app (backend on port 8000, frontend on port 3000); open `http://localhost:3000`. Cookies are Secure by default; for `http://localhost` set `COOKIE_SECURE=false` in your `.env`, or a browser that ignores Secure cookies on plain http (Safari) cannot sign in.
- `make test` runs the tests.

## Demo data

An empty app shows nothing, so fill it with simulated reports (a week of them, and the last 30 minutes):

    PYTHONPATH=backend/src DATABASE_PATH=data/app.db uv run --project backend python -m app.modules.queues.demo --seed 4

Only the last 30 minutes count, so simulated reports fade: add `--live` to keep adding a report every 5 seconds, so the page keeps moving. The shapes of the days are made up. To remove everything, stop the app, delete `data/app.db`, and start it again.

## Put it on the internet

`docs/hosting.md` has the steps: get the branch merged on GitHub, then run the two Docker images and the HTTPS proxy of `deploy/` on a small server.

## Work on it

Run `make next` to pick the next task. How the work goes: [how we work](docs/guides/how-we-work.md).

## Owners

Who owns what: [OWNERS.md](OWNERS.md).
