# Large code bases

What the factory gives a large repository: a map, short context files per folder, gate parts (`the-gate.md`, "Gate parts") and two stages (`the-gate.md`, "Two stages").

## The map

The top `AGENTS.md` holds a map: one line per top folder that says what the folder really is, and where its name misleads (a `pkg/` that holds the main program, a `test/` that is a tool). A model that reads it before it searches looks in the right place first.

A person writes the map. A model may draft it; a person then cuts what is wrong or obvious. A line that only repeats the folder's name helps nobody.

Write each folder as `` `name/` `` (with the backticks and the slash), as in `` | `cmd/` | The command-line programs | ``: the checks look for that form, and a folder written another way counts as not named.

Which tools read the map: Claude Code (with or without a `CLAUDE.md` that imports `@AGENTS.md`) and Codex load the top `AGENTS.md` by themselves; for OpenCode it was not checked (`tools.md`).

## Folder context files

A folder that is a part of the gate, or a large top folder, may hold its own short `AGENTS.md`. It adds to the top file and holds only:

- what the folder is, in one or two lines;
- how to build and test only this part (the part's commands);
- the traps: what goes wrong here, what not to touch.

What does **not** belong there:

- what a model finds by itself in a few seconds (the file list, the language, the imports);
- long style rules (the linter holds them);
- text a model wrote that nobody cut.

Which tools read a folder file: OpenCode loads it when the model reads a file of that folder; so does Claude Code when the repository has no `CLAUDE.md`, but not with the `CLAUDE.md` = `@AGENTS.md` that the installer writes; Codex does not (`tools.md`). So the top `AGENTS.md` tells every agent to read the folder files: the first line of its "Folder rules".

Keep each file short. `make readiness` will flag a folder file over 60 lines, or one that still holds `<fill in`.

## make context-files

`make context-files` (or `make context-files REPO=<folder>` for another repository; add `DRY_RUN=yes` to only see what it would do) writes:

- the map block into the top `AGENTS.md`, when it has no map (no `## Map` heading and no map markers). The block sits between two marker lines, after the file's first line (after the factory's own block, when the file starts with it). Every row says `<fill in …>`: a person fills it in. When a map is there, nothing changes; a top folder the map does not name gives one advice line;
- a short `AGENTS.md` in each folder of a gate part, or, with no parts, in each top folder with at least 10,000 lines of source, when the folder has none. A part's file holds the part's commands. The factory's own folders (`factory/`, `.github/`, `.githooks/`, `.factory/`, `.claude/`) get none; in the map, their row is already written. A folder that has its own `CLAUDE.md` gets none either: the two files would say different things to different tools, so it gives an advice line.

It gives an advice line, and writes nothing for that file, when:

- the top `AGENTS.md` is not UTF-8 text, or its factory block is broken (add the map by hand);
- the top `CLAUDE.md` does not import `@AGENTS.md` (Claude Code would not see the map);
- a top folder's name holds `|`, a backtick or a line break (it is left out of the map);
- the file, or a folder on its way, is a symlink, lies outside the repository, or is inside `.git`. It never writes through a symlink.

The map keeps every other byte of `AGENTS.md`, line endings included: a file with CRLF lines gets a block with CRLF lines. Top `vendor/`, `node_modules/`, `third_party/`, `.venv/`, `dist/` and `build/` folders are left out of the map; add a row by hand when one holds real code.

It writes only new files and the one map block, and commits nothing. In a repository set up with `factory/install`, it also adds what it wrote to the installer's record, `.factory/installed.json`, as seeds, so the installer never writes them again after you delete one. No other byte changes. Read the result, fill it in, and commit it yourself. A second run does nothing. `REPO` and `DRY_RUN` count only on the command line.

**On a large repository:** it reads `git ls-files` and the bytes of the tracked source files under 2 MB outside `vendor/`, `node_modules/`, `third_party/`, `.venv/`, `dist/` and `build/` (a larger file is skipped and counted). On Kubernetes (3.9 million lines of Go) the line count that picks the folders took 0.76 s. The time of a full `make context-files` run on it: not verified (the installer made the files in that trial). It writes only the new files and one map block.

## Finding instead of reading

A model cannot read a large repository, so it has to find the part it needs.

- **Starting points.** No tool has a symbol finder turned on. All three search text (`grep`, `rg`). On a large repository a search can return too much, or look only in one folder. So the task template asks for starting points: the folders or files to read first (`tasks.md`).
- **The map first.** The top `AGENTS.md` says where things are, and the folder files say how to build and test one part. Claude Code and Codex load the top file by themselves.
- **What the trial saw.** In the helper trial, a search limited to one folder missed a helper in a sibling folder, and that session wrote the helper again. Sessions with the map and the starting points all found it. That is three runs per arm, so it shows no effect (see "What was proven, and on what").
- **A second check.** The architecture checker (rule 10) caught the duplicate in the one run that wrote it. It is advice, not a block.

## Gate parts and the two stages

A gate part is a folder (or a few) with its own lint, type check and test commands. The gate runs the parts a change touches, and prints every other part as `not run`. The changed stage runs on each change. The complete stage runs every part, on its own: `make check-complete`, or in CI before merge or each night. The settings and exit codes are in `the-gate.md` ("Gate parts", "Two stages"). With `GATE_PARTS` empty, the gate runs as it always did.

The secret scan is not split by part. It reads every tracked file in every full run.

## Old code without tests: the first month

1. **Week 1.** Run the installer. Fill in the map and the context files of the busiest folders.
2. **Then.** Agents add tests and docs to the folders that change most. The coverage rule judges only changed lines, so old code is not blamed.
3. **Then.** Turn the gate's parts on one by one, a part per pull request, starting with a part that has tests.
4. **All along.** `make readiness` shows the progress (`readiness.md`).

## What we do not solve

- A model still cannot hold a large design in mind. Work marked `judgment` keeps a person close.
- We build no code search service or index of our own.
- The starter's skeleton, rules and examples are Python and TypeScript only.
- Files outside every part are checked by nothing unless a global command is set.
- The product rules (coverage, file length, changelog) are not run for other languages.

## What was proven, and on what

**The repository:** Kubernetes, tag v1.37.1, licence Apache-2.0 (as GitHub reports it), 3,890,027 lines of Go outside `vendor/` in 13,415 files. A partial clone, used read-only; no text of it is copied here. The starter was at factory layer 0.4.0.

All times are under shared load: another job used the machine, and the load average went from 2 to 17. They are one machine and a warm build cache. A gate on a cold cache: not verified.

- **The installer** took about 1.5 s for a dry run and a real run. It wrote a map of 13 top folders and folder files for the seven top folders of 10,000 lines or more. It stopped with a conflict on `Makefile`, which in that repository is a link; this has since been changed to a clearer message (factory 0.5.0), and not tried again on Kubernetes.
- **The gate, four parts set** (kubeadm, apimachinery, scheduler, kubectl):
  - changed stage, one part run: 39 to 49 s wall, 418 to 509 s machine time;
  - a change in no part: 27 s, and the global steps print `not run` and name the file;
  - complete stage, all parts: 55 s wall (two runs), about 500 s machine time.
- **The secret scan** took 25 to 30 s of each run, about 359 MB of temp disk. It is most of the machine time. A first scan found 358 findings in 180 files; a `testdata/` allowlist and a saved baseline for the other 247 were needed to get a clean scan. Both are the person's choice. In the trial they were an edit of the copied `factory/gitleaks.toml`, a conflict on the next upgrade; since 1.0.2 they go in the project's own `.factory/gitleaks.toml` and `.factory/gitleaks-baseline.json`, which an upgrade never touches (see "The project's own allowlist and baseline" in `the-gate.md`).
- **Go steps:** every edit was a comment line, and Go's test cache served most results. So the times show build and vet time, not real test time.
- **Readiness:** 21 of 100 before (installed, no parts), 41 of 100 after the settings, the map and the part files. The four size checks passed. Some of the rise came from the factory's own lock and lint files, which are tracked, and not from Kubernetes' files.
- **The helper trial:** a helper already formatted sizes the way a new function needed. With the map, the folder file and starting points, 3 of 3 sessions reused it. Without them, 2 of 3 reused it and 1 wrote it again. The arms differ in all three things together. Three runs per arm show whether these can change the outcome; they are not a rate, and this is not evidence that the map helps. The cost of the six sessions was 0.65 USD (a tool estimate).

**Not proven:**

- CI stages proven with no parts only. A CI run with parts set: not verified.
- Other languages than Go, and other tools than Claude Code in the helper trial: not verified.
- A cold build cache, and a rate of any kind.
- The stop gate's time inside each session: not verified.
