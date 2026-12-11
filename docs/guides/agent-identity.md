# The agent's own GitHub login

By default the agent works with your own GitHub login. Then GitHub's record cannot tell a label you set from one the agent set. This guide gives the agent a login of its own. It is optional: without it, everything works as before.

It needs a repository owned by a GitHub organization (a free one is fine). A repository of a personal account is not supported for now: a fine-grained token of another account cannot reach it. There, keep today's way.

## What it gives, and what it does not

It gives:

- GitHub's timeline names the agent's login for every label and comment the agent makes, and for the push, the pull request, the review reply and the description that `make next` sends for its build (the AI itself never pushes; `make next` does it after your yes).
- The queue (`make next`) counts `ready-for-factory` and `spec-approved` only when an approver set them. The agent's login is never an approver, even if someone lists it in `QUEUE_APPROVERS`. An approval set with the agent's login is not counted.
- A spec session posts its spec comment with the agent's login. The queue accepts a spec by the agent's login or an approver's, and nobody else's. The approval is still your `spec-approved`, set after the spec: a spec the agent edits or posts again after it is not approved.
- The pull requests `make next` opens are the agent's, not yours, so you can approve them on GitHub.

It does not give:

- GitHub has no rights per label. The agent's login can still add a label; the queue just does not count it.
- On the free plan there is no branch protection. A login with the Write role can push to `main` and merge a pull request. The guard blocks those commands, and a person catches the rest in review.
- Your own login stays on the machine. A command that drops or changes `GH_TOKEN` or git's settings (for example `env -u GH_TOKEN gh ...`) would reach your sign-in again. What stops that is the guard: it blocks changing `GH_TOKEN` and `GIT_CONFIG_*`, `gh auth switch` and `gh auth login`, and reading `~/.config/factory` and `~/.config/gh` (1.0.7, issue #344). Like every guard rule it reads the command, not what a script does: a script the agent writes and runs is not seen (the known limits of issue #336, in `factory/CHANGELOG.md` under 1.0.5). A person catches that in review. For a full split, run agent sessions on a machine or a system user where only the agent's login is signed in.
- The agent can read its own token from its shell (`GH_TOKEN`), and every program the agent starts (tests, package installs and their install scripts) gets it too. That token can do only what the steps below allow, and it expires.
- Commits keep the name and email of your git settings. Only pushes, pull requests, labels and comments use the agent's login.
- On a machine with no agent token, `make next` pushes and opens the pull request with your own login, and says so in one line. Then the pull request is yours.

## 1. Make the agent's account (the owner, on GitHub)

1. Sign out, or use a private window. Make a new GitHub account for the agent, for example `acme-agent`, with an email address of its own. GitHub calls this a machine user. Keep its password and two-factor codes with the owner.
2. As the owner, invite it to the organization as a **member**: the organization → People → Invite member, role Member. Not as an outside collaborator: a fine-grained token of an outside collaborator cannot reach the repository.
3. Sign in as `acme-agent` and accept the invitation.
4. As the owner, open the repository: Settings → Collaborators and teams → add `acme-agent` with the role **Write**. Not Maintain, not Admin. Check that the organization's base permission (Organization settings → Member privileges) is not higher than Write.
5. Fine-grained tokens must be allowed: Organization settings → Personal access tokens → allow access via fine-grained personal access tokens.

Setup and `make doctor` check this with the token: it must reach the repository, may push, and has neither Maintain nor Admin.

## 2. Make its token (as the agent's account)

1. As `acme-agent`: Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token.
2. Name: `factory agent`. Expiration: 90 days or less. Resource owner: the owner of the repository. Repository access: **Only select repositories**, this one.
3. Permissions: **Contents** read and write, **Pull requests** read and write, **Issues** read and write. **Metadata** read is added by itself. Optional: **Actions** read, if agent sessions look at CI runs (`gh run list`, `make report`); without it those are refused. Nothing else: no Administration, no Workflows.
4. Generate it and keep the page open. Do not paste the token anywhere else.

Without Workflows, GitHub refuses a push that changes `.github/workflows/`. A person pushes those changes.

An organization may have to approve the token first: Organization settings → Personal access tokens → Pending requests.

## 3. Give it to this machine

In the project, in your own terminal (not in an agent session):

```
./factory-setup --add agent-identity
```

It shows these steps, asks the agent's login, then asks for the token with the typing hidden. Paste it and press Enter. It checks the token with `gh api user` and the repository's permissions, and stops when the token belongs to another login, is refused, is not a fine-grained token, cannot reach the repository, cannot push, or has Maintain or Admin. Then it writes:

- `AGENT_LOGIN=acme-agent` in `.factory/config.env`. Commit that line in a pull request, so every machine and the queue know it. The login must not be in `QUEUE_APPROVERS`; setup stops if it is.
- the token in `~/.config/factory/agent-token`: the folder `700`, the file `600`, outside the repository. It is never on a command line, in a tracked file or on the screen.

Then run `make doctor`. It says one of:

- `agent identity: not set up (optional)`: no `AGENT_LOGIN`.
- `this machine has no agent token`: `AGENT_LOGIN` is set but this machine has no token. Agent sessions here use your own login. Run the setup command.
- `set up; agent sessions use acme-agent`: the token works, belongs to `AGENT_LOGIN`, and has Write on the repository and no more.
- `FAIL`: `AGENT_LOGIN` is in `QUEUE_APPROVERS`, the token file can be read by others or is a link, the token is refused (expired) or belongs to another login, or its access to the repository is missing, read only, or more than Write.

When the token expires, make a new one (step 2) and run the setup command again. In an agent session an expired token shows as `401` or `Bad credentials`; the session was told at its start to stop and send you here.

## On another machine

`AGENT_LOGIN` is already in `.factory/config.env`, so setup asks only for the token. The person who holds the agent's account makes it (step 2). Make one token per machine: each can be revoked on its own. Never send a token in chat or email; paste it into the setup prompt on that machine.

## How a session uses it

- **Claude Code** (also the sessions `make next` starts): the start hook adds lines to Claude Code's session file (`CLAUDE_ENV_FILE`). Before each shell command they read the token from its file into `GH_TOKEN`, and point git's https password at `gh`. The token itself is not in that file. Your own terminal keeps your login.
- **Codex, OpenCode, Qwen Code**: their hooks have no such file. Start them with `factory/scripts/as_agent.sh codex` (or `opencode`, `qwen`); `make next` does that itself for the tool in `AI_TOOL` (issue #383). It sets the same for that tool only and prints nothing. Codex may drop variables named `*TOKEN*` from its commands and its sandbox may block the network: check with `gh api user --jq .login` in a session. If it shows your login, the agent there works as you, as before.
- **`make next`'s push and pull request** (issue #436): the AI never pushes. After the session `make next` runs `git push`, `gh pr create`, and after a review `gh pr comment` and `gh pr edit`. With `AGENT_LOGIN` set and this machine's token usable, each of those runs as the agent: the same `GH_TOKEN` and git settings as above, for that one command only. The token is read from its file then, and never printed, logged or put on a command line. So the agent pushes and authors the pull request. Without `AGENT_LOGIN`, or with no token on this machine, your own sign-in pushes and authors it. A token file that is a link, open to others or not a fine-grained token stops the push: nothing goes out, and `make doctor` says why. The pre-push gate runs in the push's environment, so its checks see the agent's token, as they did in the session before. It now runs outside the AI tool's network sandbox (Codex's, for example), since `make next` is a plain script in your terminal. `GIT_TERMINAL_PROMPT=0` is set too, so a failed password helper never asks on the terminal. The token file is opened without following a link and checked on the open file (a plain file of yours, closed to others) before it is read.
- **Pushes over ssh**: an `origin` that starts with `git@` pushes with your ssh key, not the agent's token. `make doctor` notes it. Use the https address: `git remote set-url origin https://github.com/<owner>/<repo>.git`. That changes your own pushes too: run `gh auth setup-git` once, so your terminal pushes with your sign-in.

A GitHub App instead of a machine user is not supported yet: its tokens last one hour and need a helper that renews them.

## Taking it away

Delete `~/.config/factory/agent-token`, set `AGENT_LOGIN=` empty by pull request, and remove the agent's account from the repository on GitHub. Revoke the token on GitHub (as the agent's account) if it may have leaked.

## Known limits

- On a public repository the permission check sees the account's role, not what the token was granted, so `make doctor` cannot tell a token with too much access from a right one there.
- Setup stops when `origin` is not a GitHub address. `make doctor` then says the access was not checked.
- An agent spec can stand in for an approved one if the agent deletes the newer spec comment after the approval: issue [#345](https://github.com/ElevexAISystems/factory-starter/issues/345). A person catches it in review.
