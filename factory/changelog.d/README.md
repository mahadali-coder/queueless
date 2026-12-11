# Factory changelog entries

One file per change of the factory layer, so two pull requests never edit the same line. A change to a file that `factory/install` copies or generates from adds a file here named `<issue>-<short-name>.md` (the issue number, then lowercase words joined by `-`), with one line that starts with `- `. Only a release deletes an entry file.

`make changelog-release VERSION=x.y.z WHICH=factory` moves every entry under a new version heading in `factory/CHANGELOG.md`, in the order of the file names, and deletes the files. Change `factory/VERSION` yourself. This README stays.
