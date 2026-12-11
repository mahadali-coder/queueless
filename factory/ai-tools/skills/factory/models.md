# Models: profiles, routing, the model you host

Back to the map: [SKILL.md](SKILL.md). The full story: `docs/guides/local-models.md` ("Which model does which job", "Profiles: `make models`") and `docs/guides/choosing-a-setup.md`.

## Profiles

A profile is one file in `factory/profiles/` that holds every model line of one mode: the `ROUTE_` lines, `NEXT_MODEL` and `SPEC_REVIEW_WHERE`.

| Profile | Builds with | Checks and plans with | Spec review |
|---|---|---|---|
| `frontier` | hosted models | hosted models | CI |
| `hybrid` | the model you host (`NEXT_MODEL=coding`) | hosted models | CI |
| `local` | the model you host | the model you host (`ROUTE_OPEN_WEIGHT=yes`, `ROUTE_FALLBACK_MODEL=none`) | this machine |

- `make models` prints `MODEL_PROFILE`, the routing table in force, and each line that differs from the profile. A line may differ on purpose.
- `make models PROFILE=<frontier|hybrid|local>` lists the lines it would change and writes them after a yes. A person runs it. When `SPEC_REVIEW_WHERE` moves, it prints the `gh variable` lines; it never runs them.
- `./factory-setup --ai` asks the whole Models stage again (see [setup.md](setup.md)).

## Which model does which job

`factory/routing.yaml` sends each kind of job to a level; the `ROUTE_` lines of `.factory/config.env` pick the model of each level. `make models` shows the table. In the starter and a project made from it, `make routes` shows it too and `make job KIND=<kind> INPUT=<file>` runs one job.

| Line | Takes |
|---|---|
| `ROUTE_T1_ROLE`, `ROUTE_T2_ROLE` | a local role: `coding` or `fast` |
| `ROUTE_T3_MODEL`, `ROUTE_T4_MODEL` | `haiku`, `sonnet`, `opus`, or a local role (that level then runs on the model you host) |
| `ROUTE_FALLBACK_MODEL` | `haiku`, `sonnet`, `opus`, or `none`: used when the local model does not answer |
| `ROUTE_T3_CAP_USD`, `ROUTE_T4_CAP_USD`, `ROUTE_FALLBACK_CAP_USD` | the most one hosted run may spend, in US dollars |
| `ROUTE_OPEN_WEIGHT` | `yes`: the checkers run on the local `coding` model, never a hosted one |
| `ROUTE_T1_EFFORT`, `ROUTE_T2_EFFORT`, `ROUTE_T3_EFFORT`, `ROUTE_T4_EFFORT`, `ROUTE_FALLBACK_EFFORT` | `low` to `max`, `off` for a local level only; empty: the default |
| `NEXT_MODEL` | the model `make next` builds with: an alias or model id, or a local role. Empty: the T4 model. The same line in `.factory/local.env` wins on that machine |
| `MODEL_PROFILE` | the profile the lines started from |
| `OPENCODE_MODEL` | OpenCode on a hosted model, as `<provider>/<model>`. Empty: OpenCode uses the model you host |

`make eval-models` compares models on twenty small tasks and writes the scorecard. Its defaults are lines of `.factory/config.env`: `COMPARE_MODELS` (the runs, such as `coding,fast,sonnet`), `COMPARE_BASELINE` (the run the others are compared to), `COMPARE_REPEATS`, `COMPARE_CAP_USD` (the most one hosted run may spend) and `COMPARE_TOTAL_CAP_USD` (the most all hosted runs together may spend).

To move a kind to another level, change its line under `kinds:` in `factory/routing.yaml`. A kind moves down to a local level only with a scorecard of `make eval-models` that says the model keeps it.

## The model you host: `.factory/local.env`

Copy `.factory/local.env.example` to `.factory/local.env` (or set `FACTORY_LOCAL_ENV` to one shared file). Never commit it, and never put a key in it: the key is `LOCAL_API_KEY` in the shell.

| Line | Meaning |
|---|---|
| `LOCAL_BASE_URL`, `LOCAL_FAST_BASE_URL` | the `/v1` address of the coding model's server; the fast model's own, if it has one |
| `LOCAL_CODING_MODEL`, `LOCAL_FAST_MODEL` | the names of the two roles' models |
| `LOCAL_CONTEXT_TOKENS` | the models' context size; empty: each tool's default |
| `LOCAL_EXTRA_BODY`, `LOCAL_FAST_EXTRA_BODY` | extra request fields, as one JSON object |
| `LOCAL_EFFORT_CODING`, `LOCAL_EFFORT_FAST` | how a tool's effort word maps to what the model takes |
| `LOCAL_PROVIDER`, `GATEWAY_PORT` | how the gateway talks to the server (`hosted_vllm` or `openai`); its port on 127.0.0.1 |
| `GATEWAY_CLAUDE_SETTINGS`, `CODEX_PROFILE` | Claude Code or Codex on a local model, through the gateway |
| `LOCAL_FAMILY`, `LOCAL_FAST_FAMILY` | your word for each model's family, for a second review |
| `AI_TOOL` | the AI tool `make next` starts and set-up and `make doctor` check: `claude-code`, `codex`, `qwen` or `opencode`. Empty: the setup `./install.sh` installed, else Claude Code |
| `NEXT_MODEL` | this machine's `make next` model |
| `CHECKER_MODEL_URL`, `CHECKER_MODEL_NAME` | the checker model when the review runs here (see [specs.md](specs.md)) |

The gateway (starter and projects made from it): `make gateway` starts it and writes `.factory/gateway/`, `make gateway-check` asks each model one question, `make gateway-down` stops it. After a change here, `make ai-tools-local` writes the tool files again.

## Full local: keep every call on your machines

With the `local` profile no job goes to a hosted model. Check two things that are not profile lines: `CHECKER_MODEL_URL` must be the model you host, not a hosted address, and `CHECKER_VENDOR` (a setup of another family for the security checker, see [specs.md](specs.md)) must be empty or a local setup.
