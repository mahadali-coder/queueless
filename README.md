# queueless

QueueLess shows Özyeğin University students how busy campus places are right now. Students report what they see with one tap (a level from 1 to 4), and the app finds the least busy place. Reports are anonymous: no accounts, no names, no free text.

- **What it covers:** dining, markets, the library, the Sports Center, the post office, the bookstore and the shuttle stops: 20 places in six categories (`docs/specs/queues.md`).
- **How busy a place is:** the average of the reports of the last 30 minutes. A place with no recent report shows "No recent reports" and is never suggested as the least busy.
- **Where:** the page is `/queues`. The API is `GET /queues/locations`, `POST /queues/locations/{id}/reports` and `GET /queues/least-busy`.
- **Not verified on campus:** the main dining hall, the Student Center café, the bookstore and the shuttle stops are marked "unconfirmed" in the spec and need a check by a person.

## Run it

- `make dev` starts the app (backend on port 8000, frontend on port 3000); open `http://localhost:3000/queues`.
- `make test` runs the tests.

## Work on it

Run `make next` to pick the next task. How the work goes: [how we work](docs/guides/how-we-work.md).

## Owners

Who owns what: [OWNERS.md](OWNERS.md).
