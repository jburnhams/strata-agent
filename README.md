# strata-agent

A local-first agent platform implementing **Keel Core** on top of [strata-models](https://github.com/jburnhams/strata-models). The Keel design (what it must do, its decisions, evaluations and implementation status) lives in [agent-design](https://github.com/jburnhams/agent-design); this repo is the implementation. Project documentation and eval summaries are published on [GitHub Pages](https://jburnhams.github.io/strata-agent/).

`strata-models` owns GPU VRAM, cloud API keys, spend budgets, routing, and the Claude Message Batches API. `strata-agent` sits one layer above it: versioned templates and pipelines, a resumable turn engine (streaming for `high`-priority interactive runs, parked wave-batching for `normal`/`low` runs), content-addressed artifacts, structural tool/completion guards, and a React UI built on [strata-react](https://github.com/jburnhams/strata-react).

This repository is built with **agentic coding** — written largely by coding agents working against written specs (`agent-design`), strict type checks, hermetic test suites, and human review — and evolved through an **evals-led** workflow where prompt, tool, and harness changes are measured against benchmarks and back-tests.

## Workloads

### GitHub pull-request code review (`strata-agent review`)

`strata-agent review` runs the Keel three-stage review pipeline (`context` → `review` → `post`) against GitHub pull requests, bound to one exact head SHA per run ([docs/review.md](docs/review.md)):

- **Deterministic context & checkout:** fetches the exact head SHA (verified with `rev-parse`), computes the merge-base diff (`numbered` or `unified`), gathers prior reviews/threads, and wraps untrusted PR text in per-run nonced `<external>` delimiters.
- **Read-only tools, no shell:** the reviewer has no `Bash` tool. It inspects the checkout through confined tools (`ReadFile`, `Grep`, `ListFiles`, `FileDiff`) and can run only owner-configured build/test commands via `RunCheck` in a scratch copy without `.git`. Network isolation (`unshare -rn` on Linux) is required by default and `RunCheck` refuses if unavailable, unless the owner explicitly sets `require_isolation: false`.
- **Completion gate & safe posting:** `Complete` refuses unanchored or duplicate findings. Before posting one `COMMENT` review on the head SHA, the post stage checks that the head has not moved, suppresses repeats and low-confidence non-blockers, and rewrites outbound text (mentions, closing keywords, CI directives, slash commands, disclosure line).
- **Live PR status:** while reviewing, the poller adds a 👀 reaction and maintains one edited status comment with tool progress and the final outcome.
- **Evals & ReviewBench:** `strata-agent review bench` runs the production pipeline on [ReviewBench](https://github.com/review-bench/ReviewBench) tasks, `review bench-import` stores judged results for the web app's **Benchmark** screen, and [docs/review-eval.md](docs/review-eval.md) / [docs/review-prompt-changes.md](docs/review-prompt-changes.md) track the merged-PR back-test and prompt revisions.

```bash
export GITHUB_TOKEN=...                       # read PRs; also needed to post (never stored in the repo)
./strata-agent set review_repos octo/app,octo/lib
./strata-agent review run octo/app#12 --dry-run
./strata-agent review poll --post --max 5
./strata-agent review list
./strata-agent review bench-import <run-folder> --golden <ReviewBench>/golden
```

### Agentic vectorisation and still redraw

- **Vectorisation of scanned illustrations** ([agentic-vectorisation-research-spec.md](agentic-vectorisation-research-spec.md)): a hybrid deterministic-controller + bounded-VLM harness pairing cheap vision-language models with geometric fitters and contour fallbacks. In the comparison gallery, Haiku runs open a review bound to the exact SVG digest; approve to record the artifact as pipeline output, or reject to block it (open reviews expire after seven days; API callers can request the same flow with `require_approval: true`).
- **Lessons from the curriculum** ([docs/lessons.md](docs/lessons.md)): `strata-agent lesson-specs` turns a curriculum export into one spec per factual or conceptual skill, and `strata-agent lesson` has an author model write each lesson until the code checks, a judge that reads each claim against the programme's own passages, and a sanity reader (three different models) all pass.
- **Listening stories** ([docs/stories.md](docs/stories.md)): an author model writes a short read-aloud story to a spec and iterates until the code checks, a blind judge (another model) and a sanity reader (a third) all pass the exact text; `strata-agent story spec.json`.
- **Code sandbox** (`sandbox.py`): any run can be given `run_python` (a persistent REPL: state survives between calls) and `get_python_docs`, running in a sandbox (by default Monty, else a bubblewrap subprocess; eryx or QuickJS by setting; swappable behind `Runner`, setting `sandbox_runner`), with the output handed to the task. Diagrams use it first.
- **Diagrams from a brief** ([docs/diagrams.md](docs/diagrams.md)): draws a picture from a written brief (elements, labels, palette, positions, requirements) with named shapes; code checks the render, a second model judges each step.
- **Colour still redraw** ([docs/still-redraw.md](docs/still-redraw.md)): builds a clean SVG from a video still step by step, using a second model to judge whether each edit improves the render (`strata-agent author redraw`, a kind of the authoring engine).
- **3D models** ([docs/asset-models.md](docs/asset-models.md)): a model, fixed or with moving parts and physics, written as a program against the model kit (`modelkit/`) and built in a Monty or eryx sandbox (`strata-agent submit asset_model`).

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
| [docs/implementation-plan.md](docs/implementation-plan.md) | What to build next, in order, and the milestones already done (M0–M3). |
| [agentic-vectorisation-research-spec.md](agentic-vectorisation-research-spec.md) | First workload research review and experimental specification. |
| [docs/review.md](docs/review.md) | Reviewing GitHub pull requests: the pipeline, the tools, the formats, posting, ReviewBench, what is not built. |
| [docs/github-gateway.md](docs/github-gateway.md) | The shared gateway to GitHub: caching, the reserve for interactive work, who spends the allowance. |
| [docs/review-eval.md](docs/review-eval.md) | Review evaluation protocol: hypotheses, multi-provider labelling, blind scoring, dev/test split. |
| [docs/review-prompt-changes.md](docs/review-prompt-changes.md) | Reviewer prompt version log, measured precision/recall, caveats, and open work. |
| [docs/lessons.md](docs/lessons.md) | Writing a lesson from the curriculum: the spec, the three checks and the gate. |
| [docs/stories.md](docs/stories.md) | Writing a listening story, checked three ways: the gate, the tools, the first live trials. |
| [docs/diagrams.md](docs/diagrams.md) | Drawing a diagram from a written brief: render-based checks, a judge with no reference picture. |
| [docs/still-redraw.md](docs/still-redraw.md) | Redrawing a colour still as a clean SVG with a second model judging each edit. |
| [docs/asset-models.md](docs/asset-models.md) | Writing 3D models with moving parts against the model kit. |
| [docs/authoring.md](docs/authoring.md) | The shared authoring engine: atomic revisions, starters, selected tool groups for text, diagrams, redraw and vectorisation, acceptance policies and replay. |
| [docs/agent-design-gaps.md](docs/agent-design-gaps.md) | Feature-by-feature status against `agent-design` (implemented, prototype, not started). |
| [docs/progress.md](docs/progress.md) | Log of what was tried, measured, and decided. |
| [site/](site/) | Static GitHub Pages documentation site built with `strata-react` ([live site](https://jburnhams.github.io/strata-agent/)): overview, architecture, code review, SVG drawing (29 real pictures, good and bad), and every evaluation record. Its data files are generated by `site/scripts/build_data.py` (see AGENTS.md). |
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
cd site && npm ci && npm run test && npm run build  # static documentation site tests + build
```

See [tests/README.md](tests/README.md) and [web/tests/README.md](web/tests/README.md) for fixtures and conventions.
