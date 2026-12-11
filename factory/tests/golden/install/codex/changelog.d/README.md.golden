# Changelog entries

Only where `CHANGELOG_RECORD=on` in `.factory/config.env`: otherwise a change adds no file here.

One file per change, so two pull requests never edit the same line. A change to the product adds a file here named `<issue>-<short-name>.md`: the issue number, then lowercase words joined by `-`, for example `42-login-page.md`. It holds one line that starts with `- `. Only a release deletes an entry file.

`make changelog-release VERSION=x.y.z` moves every entry under a new version heading in `CHANGELOG.md`, in the order of the file names, and deletes the files. This README stays.
