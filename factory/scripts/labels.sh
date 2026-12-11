#!/bin/sh
# Creates or updates the issue labels this project uses.
# Needs gh, signed in. Run it from inside the repository: make labels

if ! command -v gh >/dev/null 2>&1; then
  echo "gh is not installed. See factory/tools.yaml."
  exit 1
fi

count=0
label() {
  gh label create "$1" --color "$2" --description "$3" --force || exit 1
  count=$((count + 1))
}

label ready-for-factory 0e8a16 "A person approved this task for an agent to build"
label blocked           b60205 "Cannot start until another issue is closed"
label from-production   5319e7 "Created from an error or a user report"
label from-monitor      fbca04 "Created by the watch from a production check or alert"
label from-drift        c5def5 "Created by the weekly drift check: a spec or doc and main disagree"
label risk-low          c2e0c6 "Docs, tests, or a change inside one module"
label risk-medium       fbca04 "Changes behaviour that users see"
label risk-high         d93f0b "Login, data, money, or control files"
# The mark a person sets on a task (docs/guides/local-models.md). No mark counts as judgment.
label routine           0e8a16 "Known kind of work with a proof command: any level the rules allow"
label judgment          5319e7 "New idea or design choice: built at T4 of the profile; read its spec closely before spec-approved"
# make next and the queue (docs: Package A design 3.3 and 3.5).
label spec-first        1d76db "No effect: every issue gets a spec step first"
label spec-approved     0e8a16 "An approver accepted the spec comment"
label in-factory        c5def5 "A factory run (make next or the queue) holds this issue"
label needs-person      d93f0b "The factory stops here; a person carries on"
label factory-hold      fbca04 "Pause the factory run at the end of its step"
# What the person who merged found (set before merging).
label review:none       c2e0c6 "Review found nothing to change"
label review:style      fef2c0 "Review found wording, naming or taste points only"
label review:defect     b60205 "Review found a defect: it would have done harm"

echo "$count labels are ready."
