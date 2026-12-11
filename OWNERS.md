# Owners

Who answers for each part of the repository, by role. A role is a job, not a person: the starter is shared, so each project says who holds the role.

- **project owner**: decides what is built and approves any change to the rules and the checks.
- **maintainers**: look after the code and the documents, and review changes to them.

`CODEOWNERS` is the file GitHub reads to ask for a review. It holds the account that holds the project owner role. Every path in it is listed here. A project that adds a new top folder or a `CODEOWNERS` path must add a row, because a test checks it.

| Path | Owner role | What it holds |
|---|---|---|
| `factory/` | project owner | Checks, scripts, tool list, tests |
| `.github/` | project owner | Workflows and templates |
| `.githooks/` | project owner | Git hooks |
| `.git` | project owner | Git's own data |
| `.claude/` | project owner | Claude Code settings and hooks |
| `.qwen` | project owner | Qwen Code settings |
| `.opencode` | project owner | OpenCode settings |
| `.codex` | project owner | Codex settings |
| `.agents` | project owner | Shared agent files |
| `.factory/` | project owner | Settings and the local log |
| `.factory/config.env` | project owner | The settings |
| `.factory/local.env` | project owner | Settings of one machine |
| `.factory/machine.json` | project owner | The record of one machine |
| `.factory/gitleaks.toml` | project owner | The project's own secret-scan allowlists |
| `.factory/gitleaks-baseline.json` | project owner | The accepted findings of the secret scan |
| `AGENTS.md` | project owner | The rules for agents |
| `opencode.json` | project owner | OpenCode settings |
| `.mcp.json` | project owner | The MCP servers an AI tool starts |
| `Makefile` | project owner | The commands |
| `GNUmakefile` | project owner | Read before `Makefile` by GNU make, so it changes every command |
| `CODEOWNERS` | project owner | Who is asked for review |
| `docs/CODEOWNERS` | project owner | Same, if kept in docs |
| `bootstrap.sh` | project owner | First set-up |
| `install.sh` | project owner | The installer |
| `factory-setup` | project owner | The set-up script of a project |
| `backend/` | maintainers | The API |
| `frontend/` | maintainers | The web app |
| `deploy/` | maintainers | The production kit: the TLS proxy, and the parts that ship and watch the app |
| `docs/` | maintainers | Guides, decisions, specs |
| `examples/` | maintainers | Example modules |
| `progress/` | maintainers | The progress record and its proof |
| `changelog.d/` | maintainers | One file per product change, for `CHANGELOG.md` |
| `training/` | maintainers | Training material |
