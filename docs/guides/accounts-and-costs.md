# Accounts and costs

What a team needs before it uses the starter, and what can cost money. The figures are from our own runs, on one machine; yours will differ.

## Accounts

| What | Needed for | Required? |
|---|---|---|
| A GitHub account for each person, signed in with `gh` | Getting the repository, issues, pull requests, CI | Yes |
| A GitHub organization that owns the repository | The project board. Its token (`BOARD_TOKEN`) is a fine-grained personal access token, which the organization must allow. See [issues-and-board.md](issues-and-board.md) | Only for the board |
| A Claude account (subscription) or an Anthropic API key | Claude Code, the default setup, and the AI checkers | Yes, for the default setup |
| An OpenAI account, for the Codex sign-in | Codex on a frontier model, the setup `codex`. See [choosing-a-setup.md](choosing-a-setup.md) | No |
| Model servers of your own | The local setups (`qwen-code`, `opencode`, `claude-code-local`, `codex-local`). See [local-models.md](local-models.md) | No |
| Docker | Local models through the gateway, the production kit, OpenObserve, a runner of your own | No |
| A host with a domain name in public DNS pointing at it | The production kit: the TLS proxy gets a public certificate for that name (ports 80 and 443 open). See [deploy/README.md](../../deploy/README.md) and [the proxy](../../deploy/proxy/README.md) | No; the deployer is not included yet |

## Your machine

| What | How much |
|---|---|
| Free disk space | Plan for at least 3 GB. The project's packages and one browser take about 1.5 GB on our machine; the download caches add more. Not measured on an empty machine |
| Time for the first install | The downloads of the tools: not measured. The whole gate takes about 10 to 15 minutes more, and the first install does not run it: `./install.sh --check` does, and so does your first push |
| Docker | Only for some parts: local models (`make gateway`), the production kit in `deploy/`, OpenObserve and a runner of your own. Not needed for the first install |

## Costs

| What | How much | Notes |
|---|---|---|
| GitHub Actions minutes | `setup-check` takes about 20 minutes. It runs on each push to `main`, every night, and on a pull request that can change the install; in the starter itself its job `person` (twice about 40 minutes more) runs every night and on the release pull request; in a project it is skipped and costs seconds. `factory-check` runs on every pull request and push to `main` | A private repository on GitHub Free has a monthly allowance. A [runner of your own](ci-runner.md) uses none of it |
| Claude Code on a subscription | The subscription's price; no charge per call | Usage counts against the plan's allowance. `make budget` shows it against your own day and week limits. See [events.md](events.md) |
| Claude Code on an API key | Per token | Every agent session, every `/validate` (five checkers) and every `make cross-check` spends tokens |
| `make compat` (the smoke test) | Each of its two sessions stops at 2 USD | See [ai-tool-setup.md](ai-tool-setup.md) |
| `make eval-checkers-claude` | Each call stops at 0.25 USD; 72 calls for the tuning cases, 12 for the held-out cases | See [checkers.md](checkers.md) |
| `make eval-models` | Our run of the effort comparison cost about 13 USD for the `sonnet` part, at API prices | See [choosing-a-setup.md](choosing-a-setup.md) |
| `make job` | Each frontier level stops at its cap (`ROUTE_T3_CAP_USD`, `ROUTE_T4_CAP_USD`) | See [local-models.md](local-models.md) |
| Local models | Your own servers and power | No charge per call |

The cost figures the tools print are the tool's own estimate at API prices. On a subscription they are not money charged.

Not verified: the GitHub Actions allowance of your plan, and what a month of normal work costs. We have no figures from a team at work yet.
