# Design brief

## 1. Goal

`strata-agent` is a local-first agent platform implementing **Keel Core** (the lean, Strata-native kernel of the Keel design in [agent-design `spec/keel/`](https://github.com/jburnhams/agent-design/tree/main/spec/keel)) on top of [strata-models](https://github.com/jburnhams/strata-models).

`strata-models` remains the single owner of GPU VRAM, cloud API keys, spend budgets, ledgers, routing, and the Claude Message Batches API. `strata-agent` sits one layer above it: defining versioned agent templates and pipelines, executing resumable multi-turn runs (both streaming interactive runs and wave-batched background runs), managing content-addressed visual and text artifacts, enforcing structural tool/completion guards, and providing a web UI for traces, costs, and visual comparison galleries.

The first real workload is **agentic vectorisation of scanned illustrations** ([agentic-vectorisation-research-spec.md](../agentic-vectorisation-research-spec.md)): a hybrid deterministic-controller + bounded-VLM harness that pairs cheap vision-language models (Haiku) with geometry/specialist backends and evaluates them against deterministic and frontier (Opus) baselines.

## 2. Architecture

- **Keel Core backend (`src/strataagent/`)**, built on [strata-python](https://github.com/jburnhams/strata-python) (`strata-python[db]`):
  - **Persistence (`models.py`, `migrations/`, `strata-db.toml`, `db.py`)**: SQLAlchemy + Alembic records in SQLite (`~/.strata-agent/strata-agent.db`, moved with `STRATA_AGENT_HOME`) or shared Postgres (`STRATA_DB_URL` / `STRATA_AGENT_DATABASE_URL`, schema `strataagent`). Core tables: `templates`, `runs`, `run_events`, `artifacts`, `pipeline_runs`.
  - **Content-addressed artifact store (`artifacts.py`)**: SHA-256 blobs on disk with DB provenance (`media_type`, `bytes`, `produced_by_run_id`, `kind`), so images, SVGs, scene graphs, and oversized tool results stay out of LLM context and are passed by reference.
  - **Resumable Turn Engine (`engine.py`)**: explicit state machine (`queued` -> `running` -> `waiting_llm` | `waiting_human` (an open clarify gate: see `clarify.py`) -> `done` | `failed` | `blocked`). High-priority runs call `strata-models`' sync OpenAI-compatible `/v1/chat/completions`; normal/low-priority runs submit a `chat` job to `strata-models`, persist `pending_llm_job_id` (the job is submitted under a name made from the run, so a stop before the commit finds it again), and park so `strata-models`' `Batcher` sweeps waves of turns into single Claude Message Batches at 50% off. Includes turn/token/spend budgets, guaranteed final-turn steer, trailing-batch overflow stubbing, `PatchToolCalls` repair, and prompt-cache collapse detection.
  - **Thinking (`thinking.py`)**: a model's own thinking sent back on later turns while the history it was written after is unchanged; off by default (`docs/thinking.md`).
  - **Tool Surface (`tools.py`)**: typed Python tool registry (MCP client later), `ToolGroup` grants and per-tool argument overrides/pinning, visibility (`loaded` / `hidden`; the list a run is offered does not change during it), tolerant input normalisation, multimodal artifact resolution, and deterministic pre-completion gates (including frozen criteria lists).
  - **Pipelines & sub-agents (`pipelines.py`)**: stage wiring combining deterministic Python stages and model stages in one `PipelineRun`, plus isolated and cache-preserving forked sub-agents.
  - **CLI & FastAPI server (`cli.py`, `server/app.py`)**: typed `/api/*` routes exported to `web/openapi.json` (`./strata-agent openapi`) and `web/src/api.generated.ts`.
- **React frontend (`web/`)**, built on [strata-react](https://github.com/jburnhams/strata-react):
  - React 19, TypeScript, Vite 8, Tailwind CSS v4 with Strata's token contract, TanStack Query (`useLoad`/`useInfiniteLoad` -> `DataView`/`InfiniteList`), MSW handlers, Storybook, and `strata-visual` screenshot tests.
  - Builds into `src/strataagent/server/static/` and is served at every non-API path.

## 3. Principles

- **Own the turn loop, delegate the models:** `strata-agent` owns state, artifacts, tools, budgets, and traces; `strata-models` owns local GPU/CPU execution, cloud API keys, spend limits, and batching.
- **Structural gates over prompt-only rules:** tool grants, argument pinning, completion checks, and read/write boundaries are enforced in Python, not just in prompts.
- **Hermetic tests by default:** isolated home and data directory per test, stripped environment overrides, outbound network blocked, real SQLite/Postgres and real HTTP over mocks.
- **Strict types and ratcheting coverage:** `pyright` strict + `ty` + `ruff` + `fail_under` coverage gate in `pyproject.toml`.
