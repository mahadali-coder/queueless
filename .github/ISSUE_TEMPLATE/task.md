---
name: Task
about: One piece of work, small enough for one pull request
title: ""
labels: ""
---

labels: the agent suggests; a person approves with ready-for-factory

## What to build

One or two sentences. Who needs it, and what they can do when it is done.

## Acceptance points

Each point can be checked with yes or no.

- [ ]
- [ ]

## Starting points

The folders or files to read first. Needed when the repository is over the size limit of make readiness; a short list, not the whole tree.

## How we know it is done

A command that says "done" or "not done", when one exists: a test, or a score with a limit. Write "none: the acceptance points only" when there is none. A task without such a command is not for a run that nobody watches.

## Spec

Link to the spec files in `docs/specs/` that this changes, if you know them. The spec step of `make next` writes the change before the build.

## Branch

The branch for this issue is named `<issue number>-<short name>`, and the pull request says `Closes #<issue number>`.

## Notes

Anything an agent should know before starting: files to look at, things to leave alone.

Only where `STEP_RECORD=on` in `.factory/config.env` (the starter itself): add the step ID on its own line, `Step: P<n>-S<n>`.
