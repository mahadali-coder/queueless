# The watch

A scheduled GitHub workflow (`.github/workflows/watch.yml`) looks at production every 15 minutes
and turns what needs a person into a GitHub issue, assigned to `ALERT_OWNER` and labelled
`from-monitor` (a check or an alert) or `from-production` (an error the app counted). It is **off** until the owner turns it on (see "Turn it on"), so a project
without production gets no red run.

Two jobs, split at the rights boundary:

| Job | Rights | Secrets | What it does |
|---|---|---|---|
| `read` | `contents: read`, `actions: read` | `APP_FEEDBACK_URL`, `APP_FEEDBACK_TOKEN`, `APP_MODEL_URL`, `APP_MODEL_NAME`, `APP_MODEL_KEY` | Runs the checks (`python3 -m deploy.watch.watch_read`, never the file path: it uses relative imports), asks the error-reading agent (`triage.py`) and writes `findings.json`. It can write nothing anywhere |
| `publish` | `issues: write`, `contents: read` | none | Checks `findings.json` against a strict schema (`findings.py`, at most 256 KB) and opens, edits, comments on and assigns issues (`publish.py`) |

Both jobs run only on `main` and only while the repository variable `WATCH_ENABLED` is `yes`.
`publish` waits for `read` and runs only after it succeeded, except in a probe run (`probe` is `yes`), where it runs even if the `read` probe failed, so the two probes show their results together. It never downloads findings from a failed `read`.
The job container is `ubuntu:24.04` pinned by digest, like the actions.
Actions are pinned by commit, and no checkout keeps its token. `github.py` holds what both jobs
share. The scripts use Python's standard library only.

## The keys

One issue per key. A check that cannot see (no answer, an unreadable time, a switch that is off)
is `not-run`: it opens nothing and never says "fine again".

| Key | Fires when | Not run when |
|---|---|---|
| `health:production` | the app's address + `/api/health/ready` does not answer 200 with `status: ok`, 3 tries over 2 minutes | no app address is set |
| `deploy:not-live` | main's head, whose gate passed more than 30 minutes ago, is not the release production names | `deployer: "off"`; release unknown; the gate has not passed, or passed 30 minutes ago or less |
| `backup:old` | the last backup is older than `backup_max_age_hours` (26 h), or there is none | `deployer: "off"`; the feedback is not read |
| `backup:offsite-old` | the newest off-host copy is older than `offsite_max_age_hours` (26 h), or there is none | `deployer: "off"` or `offsite: "off"` |
| `observe:down` | the log tool's last heartbeat is older than `observe_heartbeat_max_minutes` (45 min), or there was none | `observe: "off"`; the feedback has no heartbeat field |
| `disk:low` | less than `disk_free_min_gb` (5 GB) free on the database's disk | `observe: "off"`; free disk unknown |
| `observe:<alert>` | one of the log tool's alerts (`deploy/observe/alerts.yaml`, its `issue_key`) was called within two of its periods; fine again after two quiet periods | `observe: "off"`; the alert rows are unknown |
| `observe:unknown-alert` | the backend counted a call with a name it does not know | as above |
| `error:<ErrorType>:<METHOD> <route>` | the backend counted an unhandled error (`errors` in the feedback); labelled `from-production` | the feedback is not read |

The app's address is the secret `APP_FEEDBACK_URL`. It must be the frontend's address, because the watch reads `/api/...` paths, which only the frontend forwards.
`APP_URL` is only for a run by hand: there it replaces the address for `health:production`, and it must be the frontend's too. The workflow does not set it.

An alert entry that is misconfigured (a bad name, a `period_minutes` that is not a whole number, an `issue_key` that is not `null` or an `observe:` key) is left out, and the run's log names the entry and says why. One odd value from production (a `release` that is not plain, an error row with a bad `count`) is skipped alone; the other checks still run.

The switches and the numbers come from `deploy/service.yaml`, read with a fixed pattern. The
`heartbeat` alert opens no issue: its time is the heartbeat. An alert issue holds the alert's
name, its count and its first and last time, and says where to look; never a row of data.
An error issue holds the error's type, its route template, its count, its first and last time
and the release; never its message, a path value or any text of the request. A key outside the
issue key's characters is made safe (the others become `_`, and a short hash keeps two keys
apart).

## The error-reading agent

For each error group that is new or has grown since the last run, the `read` job asks the model
of the `fast` role where it comes from. `triage.py` runs as a child process whose environment
is exactly `PATH`, `HOME` and the three `APP_MODEL_*`: no GitHub token, no feedback token. It
reads only the group (type, place, count, last time), the backend's module names and the last
10 commits on `main` (sha7 and first line). One call, no tools, 30 seconds at most.

The answer is kept only if every field is from a closed list (`publish.check_guess`): the
group's key, `area` a module name or `unknown`, `suspect` one of those sha7s or none. The issue
then carries one line, "Agent's guess (model output, may be wrong): area `<module>`, suspect
`<sha7>`". Anything else, or no answer, is no guess, and the next group still runs; if the agent was asked about the group in that run, an earlier guess line is cleared, and if it was not asked, the earlier line stays. It decides
nothing: a person reads the issue.

At most 3 groups a run and 20 a UTC day, counted from the earlier runs' findings
(`triage_calls`). Each error in the findings says if the agent read it (`agent`); a group beyond the 3 of a run is read in a later run even if it has not grown; a run whose findings cannot be read counts as the whole day. Without
`APP_MODEL_URL` or `APP_MODEL_NAME` the agent is not run and the errors still become issues. `APP_MODEL_URL` must be `https://`, or plain `http://` to 127.0.0.1, localhost or [::1] (as `deploy/observe/apply.py` does); anything else and the agent is not run, the key is not sent, and the findings hold a `not-run` `observe:agent` item that says why.

The last run's findings are read from the `findings` artifact of this repository's own `watch.yml` runs on `main` started by `schedule` or `workflow_dispatch`; an artifact from a fork or from another event is ignored, and if GitHub cannot list those runs the whole day counts as used.

## The noise rules

1. One issue per key: a hidden marker `<!-- feedback-key: … -->` at the end of the body. Only
   issues made by `github-actions[bot]` count.
2. At most 10 new issues a UTC day, counted from GitHub.
3. Keys over the limit are listed by title in one `overflow:<UTC date>` issue, edited as more
   come; never dropped. Each gets its own issue on a later day if it is still seen.
4. Body edits do not notify. A comment ("seen again after it was closed", "fine again") is at
   most one per issue a UTC day.

A check that is fine again gets one "fine again" comment on its open issue; a person closes it.
A closed issue that fires again gets one comment and stays closed; a person decides whether to
reopen it.

## Turn it on

The owner runs these at a prompt, in the project's checkout (each `gh secret set` asks for the
value, so it never goes into the shell history):

```sh
make labels                                   # makes from-monitor and from-production
gh secret set APP_FEEDBACK_URL                # the app's address, https://<site address>: the frontend's, never the backend's, because the watch reads `/api/...` paths
gh secret set APP_FEEDBACK_TOKEN              # the backend's FEEDBACK_READ_TOKEN
gh secret set APP_MODEL_URL                   # optional: the `fast` role's address
gh secret set APP_MODEL_NAME                  # optional: the `fast` role's model name
gh secret set APP_MODEL_KEY                   # optional: its key
gh variable set ALERT_OWNER --body "<name>"   # the GitHub login that gets the issues
gh variable set WATCH_ENABLED --body yes
```

`ALERT_OWNER` holds the same login as `alert_owner` in `deploy/service.yaml`. While it is empty
or still the placeholder, the issues are made unassigned and the run ends red. A self-hosted
runner is used when `CI_RUNNER` names one. To turn the watch off: `gh variable set
WATCH_ENABLED --body no`.

## The probes

Start the workflow by hand with `probe` set to `yes`:

```sh
gh workflow run watch.yml -f probe=yes
```

The `read` job then tries what its token must not do: create a branch, write a file, open an
issue, comment on one, start a workflow; and, with the app's read token, write the feedback
and send an alert. It also checks that the job has no ssh agent and no `~/.ssh`. The `publish`
job tries to create a branch, write a file, open a pull request and start a workflow. Each call
is built so it cannot succeed; an answer of 403 or 404 is "refused". Any other answer, 422
included, makes the run red. With `disk_drill` set to `yes`, `disk:low` fires for that one run,
and the next scheduled run says "fine again".

## Known limit

Nothing watches the watch. If the schedule stops (GitHub turns off the schedule of a public
repository with no activity for 60 days, or the runner is gone), no issue says so. Look at the
Actions tab now and then; a person who expects issues and sees none checks that the last `watch`
run is recent.
