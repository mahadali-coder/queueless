# Recording progress

This page describes the starter's own journal. A project has it only with `STEP_RECORD=on` in `.factory/config.env`, and the changelog file only with `CHANGELOG_RECORD=on`. Without them a project has no step file, no `Step:` line and no per-change changelog file: the issue number is the link (branch `<n>-<short name>`, `Closes #<n>`). With `STEP_RECORD=on`, `make start` needs `STEP=<step ID>` and each commit ends with `Step: <step ID>`.

Every step gets one entry **before** the check for that step runs. The entry is its own file, `progress/steps/<step ID>.md`, so two pull requests never edit the same file.

## Why

The record is the source for the final report and the training material. What is not written down at the time is forgotten or remembered wrongly.

## The entry

Copy the block from `progress/PROGRESS.md` into a new file `progress/steps/<step ID>.md` (for example `progress/steps/P2-S3.md`), and fill every field. `progress/PROGRESS.md` keeps the block to copy and the older entries; do not add new entries to it:

1. **ID, date, title.** The ID is `P<phase>-S<step>`, for example `P2-S3`.
2. **Who did it, and who approved it.**
3. **What we did, and what we expected.**
4. **Proof.** A saved file, a commit or a link. A sentence is not proof.
5. **Time spent and cost.** Write "not recorded" if you did not measure. Never guess.
6. **Problems and how we fixed them.**
7. **Tools added or changed.**
8. **One lesson.**

Add entries; never rewrite one. A correction is a new entry.

## The commit

End every commit message with the step:

    Step: P2-S3

The empty commit that `make start ISSUE=<n> NAME=<short-name> STEP=<step>` makes has the line too: `Start #<n>`, an empty line, `Step: <step>`. It changes no file, so the check does not ask for an entry of its step yet; the first task commit adds the entry. A bare `Start #<n>` from older history is still let through, so the check does not make the Step line of a new start commit; `make start` does. Any other commit without a Step line fails.

## The check

`make progress-check` reads the commits on your branch and fails if a step named in a commit has no entry.

It finds a step by its file `progress/steps/<step ID>.md`. The folder is always `progress/steps/` at the top of the repository, whatever `PROGRESS_FILE` says.

A task changes only its own files in `progress/`. No shared list is needed, so two tasks that run at the same time never conflict there.

### Move-over from `progress/step-index.txt`

Older projects have one shared list, `progress/step-index.txt`, with a step ID on each line. While the file exists, the check still reads it, together with the step files; it is never required, and new installs and new projects of the installer do not get it. The file set by `PROGRESS_FILE` in `.factory/config.env` (default `progress/step-index.txt`) may hold:

- a progress record, where each entry starts with a heading such as `## 2026-01-15 · P2-S3 · Title`
- a plain list with one step ID per line

To remove it, give each ID in it a file, then delete the list and the setting:

    for id in $(grep -E '^P[0-9]+-S[0-9]+[a-z]?$' progress/step-index.txt); do
      [ -e progress/steps/$id.md ] || printf '## %s\n' "$id" > progress/steps/$id.md
    done
    git rm progress/step-index.txt

Then delete the line `PROGRESS_FILE=...` from `.factory/config.env` (the default is only read if the file exists). Do it in one pull request of its own, and not while other tasks are open that add a line to the list.
