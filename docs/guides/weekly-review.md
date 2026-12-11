# Weekly review

Once a week, 30 minutes. Look at the numbers, choose one change, write it down.

## Before you start

- `REPORT_DIR` in `.factory/config.env` names the folder for the summary. Set it once.
- Set `BILLING` to `subscription` or `api`.
- Set `INFRA_COSTS_FILE` to the file where you type the real bill; the bill section needs it.
- Set `LOG_ARCHIVE_DIR` and run `make logs-archive`: the local log keeps 30 days, the archive keeps the weeks after that.
- With `BILLING=subscription`, the cost lines are usage of the allowance, not money. They are the tool's estimate at API prices.

## The steps

1. Run `make report`. It writes the last full week to `<REPORT_DIR>/<week>.md`. Open that file.
2. Read the groups in order: Delivery, Reliability, Initiatives, Vigilance, Efficiency, Infrastructure. "No data yet", "not measured" and "not recorded" are not zero. In Efficiency, gate time is how long the gate took; gate machine time is the CPU time its commands used, on all machines together, so on a large repository it shows what the gate costs in machines. The changed and the complete stage of one CI job count as one gate run, and a complete stage that had nothing to do is not counted (see `events.md`, "The gate run, `gate_id`").
3. Run `make budget`. It shows usage so far against the day and week limits.
4. In the first week of a month, do the bill check. Enter the real bill in the infrastructure costs file, run `make report` again, and read the bill section.
5. Pick one thing to improve. Only one. Choose the number that worries you most, or the one you can change this week.
6. Record the decision as a progress entry with the eight fields (see `docs/guides/recording-progress.md` and the block in `progress/PROGRESS.md`).

## Keep it short

If the summary is not clear, fix the summary first. Do not start a second change.
