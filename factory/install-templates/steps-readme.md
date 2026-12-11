# Steps

Only where `STEP_RECORD=on` in `.factory/config.env`: otherwise the project keeps no step record and this folder stays empty.

One file per step, so two pull requests never edit the same line. A step adds `<step ID>.md` here, for example `P1-S3.md`, which holds the step's progress entry: copy the block of `progress/PROGRESS.md` (or of your progress template) into it. New entries go here, not in a shared file.

`make progress-check` finds a step by its file here. The file name is the step ID.
