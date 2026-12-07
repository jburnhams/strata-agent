# strata-agent

A local-first agent platform implementing **Keel Core** on top of [strata-models](https://github.com/jburnhams/strata-models). The Keel design (what it must do, its decisions, evaluations and implementation status) lives in [agent-design](https://github.com/jburnhams/agent-design); this repo is the implementation.

`strata-models` owns GPU VRAM, cloud API keys, spend budgets, routing, and the Claude Message Batches API. `strata-agent` sits one layer above it: versioned templates and pipelines, a resumable turn engine (streaming for `high`-priority interactive runs, parked wave-batching for `normal`/`low` runs), content-addressed artifacts, structural tool/completion guards, and a React UI built on [strata-react](https://github.com/jburnhams/strata-react).

The first target workload is **agentic vectorisation of scanned illustrations** ([agentic-vectorisation-research-spec.md](agentic-vectorisation-research-spec.md)).

In the vectorisation comparison gallery, Haiku runs open a review for the exact SVG they produce. Approve it to record the artifact as the pipeline output, or reject it to block the pipeline. Open reviews expire after seven days. API callers can request the same flow with `require_approval: true`.

## Quick start

```bash
uv sync                                   # creates .venv from uv.lock
./strata-agent doctor                     # check the environment
./strata-agent serve                      # starts FastAPI + React app on http://127.0.0.1:8360/
```

The server skeleton, settings, error handling, `/api/system`, database layer, and common CLI commands come from [strata-python](https://github.com/jburnhams/strata-python) (`strata-python[db]`). Records live in SQLite (`~/.strata-agent/strata-agent.db`, moved with `STRATA_AGENT_HOME`) unless `STRATA_DB_URL` or `STRATA_AGENT_DATABASE_URL` names a shared Postgres database (schema `strataagent`).

For hot-reload frontend development, run `./strata-agent serve` in one terminal and `cd web && npm run dev` in another (Vite proxies `/api` to `127.0.0.1:8360`).

## Documentation

| Document | What it is |
|---|---|
| [agent-design](https://github.com/jburnhams/agent-design) | The Keel design: requirements, decisions with rejected alternatives, evaluations, and which features exist in this repo. |
| [docs/overview.md](docs/overview.md) | The design brief: Keel Core architecture, `strata-models` seam, layout. |
| [docs/implementation-plan.md](docs/implementation-plan.md) | Milestones (M0–M3) and what to build next, in order. |
| [agentic-vectorisation-research-spec.md](agentic-vectorisation-research-spec.md) | First workload research review and experimental specification. |
| [docs/review.md](docs/review.md) | Reviewing GitHub pull requests: the pipeline, the tools, the formats, posting, what is not built. |
| [docs/progress.md](docs/progress.md) | Log of what was tried, measured, and decided. |
| [AGENTS.md](AGENTS.md) | Repository conventions and commands (for people and coding agents). |

## Tests

```bash
uv sync                                 # runtime + dev dependencies from uv.lock
uv run pytest tests/unit --cov          # unit tests + coverage (CI gates on fail_under in pyproject.toml)
uv run pytest tests/integration -n auto # CLI and HTTP API end-to-end
uv run pytest tests/unit --pg           # unit suite on a throwaway Postgres
uv run strata-db check                  # migrations match the models
scripts/check                           # full Python gate: lockfile, ruff, pyright strict, ty, unit tests + coverage
cd web && npm run lint                  # Vite+: Oxfmt check + Oxlint with type information
cd web && npm run api-types:check       # api.generated.ts matches web/openapi.json
cd web && npm run test:coverage:gate    # web unit + jsdom integration tests against coverage-floor.json
```

See [tests/README.md](tests/README.md) and [web/tests/README.md](web/tests/README.md) for fixtures and conventions.
