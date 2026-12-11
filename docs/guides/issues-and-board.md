# Issues and the board

Every piece of work starts from a GitHub issue. A project board shows those same issues as cards in five columns. The board is a view: it is not a second task list, and nothing is typed into it twice.

## Why

- A person can see at a glance what is waiting, what is being built and what is done.
- Every pull request names its issue, so a change can always be traced back to the reason for it.
- Nobody has to move cards by hand. CI moves them from what happens to the pull request; it also moves a closed issue to `Done`.

## The rule

1. **An issue before any code.** Use the "Task" template. For set-up work too.
2. **Name the branch `<issue number>-<short name>`**, for example `12-add-login`. Start the work with `make start ISSUE=<n> NAME=<short-name>`: it makes the branch from `origin/main`, adds one empty commit (`Start #<n>`) and pushes it with your own `git push` (the pre-push check runs). Where `STEP_RECORD=on` (the starter) add `STEP=<step>`, for example `STEP=P1-S2`: the commit then ends with `Step: <step>`, and without `STEP=` it stops and writes no commit. It then assigns the issue to you (and to `AGENT_LOGIN` when that account can be assigned), best effort: a failure prints one line and the work goes on. It adds a `Co-Authored-By` trailer only if you give one, for example `CO_AUTHOR="Name <address>"`: a person's own commit gets no agent's trailer. A long-lived branch that collects several tasks before they go to `main` (a "way branch") can be the start instead: give `BASE=<branch>`, for example `make start ISSUE=12 NAME=add-login BASE=release`. The branch then starts from `origin/release`, the push checks the changes since that branch (`CHECK_BASE=origin/release`, unless you set `CHECK_BASE` yourself), and its pull request goes into that branch. BASE counts only on the command line. On that push CI moves the card to `In progress`, before any test is written (on a personal account without `BOARD_TOKEN`, `make start` itself does, with your sign-in). A person runs it (or `make next` runs it for that person): an agent never pushes, in a build session a person started with `make next` (prompt `factory/next/build-prompt.md`, task file `.factory/next/issue-<n>.md`) too: there `make next` pushes and opens the pull request after the session, when the person says yes; a spec session never pushes. See `next.md`. Its last line is the next step: `next: open your AI tool in <folder> (branch <n>-<short name>) and write the first test.` (on a personal account's board, the line about the card comes after it) It opens no AI tool and posts no spec; for an approved issue, `make next N=<n>` does both, for a `judgment` issue too.
3. **The pull request says `Closes #n`** when it finishes the issue, or `Refs #n` when it only helps. The template has both lines. On the merge, the issues of the branch's number and of a closing keyword (`Closes`, `Fixes`, `Resolves`, in any case) go to `Done` and are closed. An issue named only by `Refs #n` stays where it is and stays open.
   An explicit `Refs #n` (with no `Closes #n`) overrides the branch's number: on branch `12-part-one`, `Refs #12` leaves #12 open.
4. **Only CI moves cards and posts comments.** On a personal account without `BOARD_TOKEN` your own sign-in does part of it instead: see "A personal account instead of an organization". An agent and a person never do it by hand in the normal flow.

A feature issue waits for the label `ready-for-factory`. Only a person sets it: they tell the agent "I approve #n" and confirm in the prompt, or add the label on GitHub. The agent never sets it by itself. It is the only label a task needs to be offered. `make next` then runs a spec step first, and the build waits for `spec-approved` on the spec comment.

The gate has a step for the rule: `issue_link`. See "The issue link" in `the-gate.md`.

## The five columns

| Column | Meaning |
|---|---|
| `Backlog` | The issue is open and nobody has started |
| `Ready` | A person set `ready-for-factory`: an agent may build it |
| `In progress` | The branch is pushed (the work started), or a pull request is open as a draft |
| `Review` | A pull request is open and ready for a person to review |
| `Done` | The pull request was merged, or the issue was closed |

What moves a card:

| Event | The card goes to |
|---|---|
| An issue is opened | `Backlog` |
| The label `ready-for-factory` is added (card in `Backlog`) | `Ready` |
| The branch is pushed (`make start`, or any push of `<n>-<short name>` while no pull request is open for it) | `In progress` (only from `Backlog` or `Ready`, or with no card; never back from `Review` or `Done`) |
| A pull request that names the issue is opened as a draft, or turned back into a draft | `In progress` |
| That pull request is opened as ready, or marked ready for review | `Review` |
| That pull request is merged | `Done`, and the issue is closed (only the branch's number and `Closes`/`Fixes`/`Resolves`; a `Refs #n` issue stays where it is) |
| That pull request is closed without a merge | `Ready` (only if the card was in `In progress` or `Review`) |
| The issue is closed | `Done` (by the board workflow, also when closed as not planned) |
| The issue is reopened | `In progress` if a branch `<n>-...` is on origin, else `Ready` |

A card is never moved back over a choice a person made. A parent issue with sub-issues is `Done` when all of them are `Done`, and `In progress` when any of them is working; a closed parent stays in `Done`.

A pull request counts for the first five issues it names (the branch's number first, then the description in order); the job log says how many were left out. A pull request from a fork: the board does nothing for it (no move, no comment), and the job log says so in one line.

An issue opened before the board was set up has no card. Add it by hand (board > Add item), once.

Every board run for a pull request (a push, or the end of the gate, too) reads the pull request's state from GitHub at that moment and sets its cards from it: a draft is `In progress`, ready is `Review`, merged is `Done`. A run that is not one of the events in the table only corrects a card that is in `In progress` or `Review`, so a card a person moved elsewhere stays. A board run that was lost or cancelled is healed by the next one, because GitHub keeps only one waiting run per issue or pull request: a newer waiting run cancels the older one.

## The comments

CI posts two kinds of comment on the issue. Both are edited again on the next run, never repeated.

- **A progress comment** for each progress entry (`progress/PROGRESS.md`) of the pull request. It starts with a hidden `<!-- progress:<step> -->` line.
- **One status comment**, which starts with `<!-- status -->`. It shows the live state: the pull request, the card's column, the result of the gate and the commits.
  Before a pull request is open, the push of `make start` writes it: the work started, on which branch, and the column.

Two things to know:

- A run for the issue (opened, labelled) and a run for a pull request that names it are in different queues, so they can race: both may move the same card at the same moment. The next run for the pull request sets the card again.
- Two pull requests that name the same issue share one status comment: it shows the one that ran last.

## Who holds the token

The board job needs a token that can change the project. That token is the repository secret `BOARD_TOKEN`.

- Only the workflow `.github/workflows/board.yml` reads it, and only in its last step.
- The card moves on a push in two parts. A push runs the branch's own copy of a workflow, and anyone who can push a branch can change that copy. So the push workflow, `.github/workflows/start.yml`, never holds a token: it has no rights, reads no secret, checks out nothing and only ends. When it has ended, `board.yml` runs from the default branch's copy, with the token, and moves the card.
- The workflow runs the code from the default branch, never the code of a pull request.
- Limit, not fixed here on GitHub Free with a private repository: `BOARD_TOKEN` is a repository secret, so someone who can push a branch could add a new workflow of their own that reads it. Give push rights only to people you trust with the token. With GitHub Pro or Team, or a public repository, close it with an environment (Step 4b). GitHub Free has no environment secrets and no deployment branch rules in a private repository, so there the limit stays.
- The job is advice only. If GitHub gives an error, the `board` job turns red. The gate does not.
- Without set-up (no secret, or no project number in `.factory/config.env`) the job says so and does nothing. Without the secret it installs nothing either, so a project with no board pays only for a job that prints one line.

The token is never written in a file, on a command line or in a chat.

## Set up the board

On an organization, `./factory-setup` makes the board (step 5) and stores the token you make as the secret (step 4). For the organization's policy (step 2) it asks whether you are an owner and gives instructions; you make the token yourself (step 3) and paste it at gh's prompt. It does not do step 4b. On a personal account it makes the board with your own gh sign-in and asks for no token: see "A personal account instead of an organization" below. See `setup.md`. The steps stay here for doing it by hand.

Do this once for a repository. It takes about ten minutes. The words below are for an organization; the last part says what differs for a personal account.

### Step 1: let your sign-in manage projects

Run:

    gh auth refresh -s project

Follow the steps in the browser. Check it with `gh auth status`: the list of permissions must include `project`.

### Step 2: allow fine-grained tokens in the organization

An organization owner opens `github.com/organizations/<org>/settings/personal-access-tokens` and allows fine-grained personal access tokens. If the organization asks for approval of each token, the owner approves the one from Step 3.

### Step 3: make the token

Open `github.com/settings/personal-access-tokens/new` and fill in:

- Token name: `board-<repo>`.
- Resource owner: the organization.
- Expires: 90 days.
- Repository access: only the selected repository, `<org>/<repo>`.
- Repository permissions: Issues: read and write. Pull requests: read and write. Contents: read. Actions: read (the board reads the result of the gate). Metadata: read is added by GitHub on its own.
- Organization permissions: Projects: read and write.

Create the token and copy it. GitHub shows it once.

### Step 4: keep the token as a repository secret

Run:

    gh secret set BOARD_TOKEN --repo <org>/<repo>

Paste the token at the prompt and press Enter. Do not put the token on the command line: it would stay in the shell history. The token lives only in the repository secret, never on a machine and never in a file. Check it with `gh secret list`: it shows the name `BOARD_TOKEN` and never the value.

### Step 4b: keep the token in an environment (GitHub Pro or Team, or a public repository)

On GitHub Free a private repository has no environment secrets and no deployment branch rules: skip this step there, and the limit in "Who holds the token" stays. Elsewhere, an environment that only the default branch may use keeps the token from any workflow a branch adds. `board.yml` names the environment in the repository variable `BOARD_ENVIRONMENT`; while the variable is empty, the job has no environment and reads the repository secret.

1. Settings > Environments > New environment. Name: `board`.
2. Under "Deployment branches and tags", choose "Selected branches and tags" and add one rule: the default branch's name (for example `main`). No reviewers are needed.
3. Keep the token there, not in the repository. Paste it at the prompt:

        gh secret set BOARD_TOKEN --env board --repo <org>/<repo>

4. Name the environment for the workflow. Type `board` at the prompt:

        gh variable set BOARD_ENVIRONMENT --repo <org>/<repo>

5. Remove the repository secret: `gh secret delete BOARD_TOKEN --repo <org>/<repo>`. Check with `gh secret list --env board --repo <org>/<repo>`.

The rule is matched against the run's branch. A run for a pull request into another branch than the default one (a "way" branch) then may not use the environment, and its `board` job turns red: its cards are not moved by that run. The job is advice only; the next run on the default branch sets the cards.

### Step 5: make the board

Run:

    make board

It finds the organization's project for this repository, or makes it, links it to the repository and gives it the five columns. When it is done it prints two lines. Paste them into `.factory/config.env` and commit them. They must reach the default branch (merge that change): `board.yml` reads the default branch's copy, never the one on a pull request.

    BOARD_OWNER=<org>
    BOARD_PROJECT=<number>

`make board` also prints the permissions of Step 3 again. Closed issues move to `Done` by the board workflow, so nothing is switched on by hand in the project.

### Step 6: check it

Open a new issue. Within a minute a card for it appears in `Backlog`. If it does not, open the `board` job in the Actions tab and read its first red line.

### Renew the token

A token that expires makes the `board` job red, and the cards stop moving. Put the date in a calendar, and renew the token a week before: make a new one as in Step 3 and store it again as in Step 4.

### A personal account instead of an organization

A fine-grained token cannot reach a project that a person owns, so on a personal account the board works without a stored token:

- **The board.** `./factory-setup` (its Board stage) or `make board` makes it with your own gh sign-in (`gh auth login -s workflow,project`), links it to the repository, gives it the five columns and writes `BOARD_OWNER` (your user name) and `BOARD_PROJECT`. One line gives its address, `https://github.com/users/<you>/projects/<number>`. The set-up issue's card goes to `In progress`. No token is asked for or stored. Steps 2 to 4 do not apply.
- **In progress.** `make start` and `make next` move the issue's card to `In progress` (only from `Backlog` or `Ready`, or with no card: they add it) with your own sign-in, right after the push. It is best effort: if GitHub says no, one line says so and the work goes on; move the card by hand.
- **Done.** GitHub's built-in project workflows "Item closed" and "Pull request merged" set a card to `Done`. They are on in a new project and need no token. The API can read them but not turn them on, so the set-up reads them; if one is off it names the one page to click: the board's `Workflows` page (`https://github.com/users/<you>/projects/<number>/workflows`), the workflow, `Edit`, then `Save and turn on workflow`.
- **What is not moved without a token:** a new issue's card (`Backlog`), the move to `Ready`, `Review`, a closed pull request, a reopened issue, and the progress and status comments. An issue gets its card at `make next` or `make start` at the latest. To add every new issue at once, turn on the built-in workflow "Auto-add to project" on the same `Workflows` page (GitHub limits how many a free account may have).
- **A deleted board.** `./factory-setup` only checks the two settings, so it does not notice a board deleted on GitHub: run `make board` to make it again (then update `BOARD_PROJECT`).
- **Optional: a classic token.** For the CI moves and comments too, make a token (classic) with the scopes `repo` and `project` at `github.com/settings/tokens/new`, and store it as in Step 4, with your repository's name. `board.yml` then works as on an organization. Without it, `board.yml` stays off and prints one line. A classic token reaches every repository and project of your account, which is why it is not the default.

## Who works on what: the assignee

The board's assignee field and GitHub's "Assigned to me" show who works on an issue. The factory fills it in, best effort (a failure prints one line and never stops the work):

- `make next` and `make start` assign the issue they take to you, and to the agent's login when `AGENT_LOGIN` is set and that account can be assigned.
- `./factory-setup` assigns the set-up issue to you.
- When `make next` gives an issue back (after the spec step, a failed start, or `make next FREE=<n>`), it takes off only the logins it added. It keeps them in `.factory/next/assigned-<n>.txt` in your main checkout (git ignores it). An assignee a person set before the claim stays, also when that person is you. A login the factory added is taken off, even if you assigned yourself again after the claim.

## A card is wrong

Move it by hand on the board. The next event on that issue may move it again, because CI follows the events and the state of the pull request. If the card keeps going to the wrong column, the pull request probably names the wrong issue: fix its branch name or its `Closes #n` line.

## Not verified

- The environment of Step 4b: written from GitHub's documentation. That a job with an empty `environment:` (the variable not set) runs as before, and the red board job for a pull request into another branch, were not seen on GitHub: the repositories here are private on GitHub Free.
- The move on a push (`start.yml`, then `board.yml`): tested with recorded events, not yet seen on GitHub.
- The board with a personal account (issue #407): made, linked, card moves and GitHub's Done workflows read, all tested with a recorded GitHub, not yet tried on a real personal account. In particular not seen: that `createProjectV2` with your user's id and `linkProjectV2ToRepository` work with gh's `project` scope; that a closed issue's card still goes to `Done` after the columns are replaced (the `Done` option keeps its id for this reason); the Workflows page's address.
- A token that has expired: the red `board` job is what the design expects; the day it happens was not seen.
- A repository with many hundreds of cards.
- The click path in Step 2 and Step 3 follows the pages of GitHub today. GitHub changes its pages.
- The closed and reopened moves in a real run: tested with recorded events, not yet seen on GitHub.
- GitHub's own runners: the real run used one self-hosted runner (`CI_RUNNER`); GitHub's runners were not available.
- A pull request from a fork: the board ignores it; not tried with a real fork.
- The first pull request that brings the board into a project: its gate runs main's older copy, which has no `board.py` yet (the facts step says so and goes on); not tried.
