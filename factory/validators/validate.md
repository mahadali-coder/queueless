# Validate

Run the gate, then the five read-only checkers, and write one report. The report is advice for the author and the reviewer. It does not block a merge.

## Steps

1. Run `factory/scripts/validate.sh prepare`. If the person gave a spec path, add `--spec <path>`. If the work belongs to a task, add `--task <number>` before `prepare`.
   - Exit 2 means the gate failed or there is nothing to check. Stop here, show the message, and start no checker. No AI tokens are spent on checkers.
   - Exit 0 prints five things: the task name, the folder, the spec, the rules file, and the list of checkers to run (the line that starts with `run:`). It may print one more line that starts with `ask:`: a checker that another setup answers (`CHECKER_VENDOR`).
2. Start each checker in the `run:` list as a read-only helper. Start them at the same time if your tool can; one after another if it cannot. Give each one only this message, with the folder filled in:
   - spec: "Read `<folder>/spec.md`, `<folder>/specs.md` if it exists, and `<folder>/change.diff`. Check the change against the spec."
   - security: "Read `<folder>/change.diff`, and `<folder>/spec.md` if it exists. Check the change."
   - test: "Read `<folder>/change.diff`, and `<folder>/spec.md` if it exists. Check the change."
   - architecture: "Read the rules file named after `rules:` and `<folder>/change.diff`. Check the change against the rules."
   - docs: "Read `<folder>/docs.md` and `<folder>/change.diff`. Check the change against the docs."
   - For each checker on an `ask:` line, run `factory/scripts/validate.sh ask <checker>` instead of starting a helper. It saves and collects the answer itself. Exit 1 means that checker did not run: the report shows it as WARN with the reason, never as a pass.
3. For each checker on the `run:` line, save its whole answer, unchanged, as the file `<folder>/<checker>.raw.txt`. Do not shorten it, correct it or add to it. Then run `factory/scripts/validate.sh collect <checker>`.
4. Run `factory/scripts/validate.sh report`. Show its six lines to the person, and the path of the report.

## After the report

- A checker only reads and reports. You, the main session, make the fixes.
- For each FAIL: fix it and run the steps again, or ask the person to record an override in the pull request. Do not decide by yourself that a finding is wrong.
- A WARN is for the person to read. It needs no action from you.
- Do not close the task because the checkers passed. A person reads the report first.
