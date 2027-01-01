# Implementation plan

What to build next, as numbered items ready to be picked up, then what is done. The order comes from reconciling this code with [agent-design](https://github.com/jburnhams/agent-design) on 2026-12-31; the feature-by-feature status is in [agent-design-gaps.md](agent-design-gaps.md).

## Next

Five phases of numbered items. An item is one piece of work and one pull request, or two when the design changes ([agent-design](https://github.com/jburnhams/agent-design) first, with its decision row). "Needs" names the items that must be merged first, or a decision that is the owner's. An item cites its design text where one exists; the items of phase 2 get theirs from 2.1.

Before these, on 2026-12-31, the record was made true (called phase 0 in the reconciliation): agent-design's pin moved to this repository's `ad81da2` and its feature records were re-read, model sources (`spec/keel/run-spec.md` §3f) and the other code built without design text were written into the design, and [agent-design-gaps.md](agent-design-gaps.md) was made again from those records.

Rules for every item: a change to what Keel does starts in agent-design; a new option is tried as a drawn share of real work with its outcome recorded, not as a benchmark run; bulk authoring goes in batches of ten; a live workload moves to a new path alone, behind a setting, with the old path kept for a week of real runs.

### Phase 1: steady what runs today

Ends when every ending of a live run has a cause that can be read, and the known gaps in built code are closed.

| Item | What | Done when | Needs |
|---|---|---|---|
| 1.1 | **Done** 2027-01-01, except that runs a harness drives inline (and their sub-agents) and model calls made inside a tool handler still wait in place (`running`, lease renewed) rather than going back to `queued`. Close stale runs and report stranded ones (`spec/keel/run-spec.md` §3f): a run waiting on a spent plan or a lapsed lease. | No run is `running` past its lease; stranded runs are listed on the System page. | |
| 1.2 | **Done** 2026-12-31 (stored runs with no recorded fact stay without a class): a reason class on every authoring ending that is not `done`: source fault, missing artwork, readers disagree, reader could not run, turn or budget limit, harness fault, cancelled by a person. Backfill the stored runs. | Every stored round template run that did not end `done` has a class, and the Authoring page counts them. | |
| 1.3 | Fix the three largest classes from 1.2 that are faults of this code, one pull request each. | A fresh batch of ten round templates is run and its `done` share recorded beside the earlier one. | 1.2 |
| 1.4 | **Done** 2027-01-01 (shows once strata-models is deployed with `/api/list-cost`). Model sources, cost: a list cost on every turn served over ACP, and a limit that needs no price (R23) checked at admission. | A run over ACP stops at its token or time limit, and its page shows a list cost. | |
| 1.5 | Model sources, availability: `on_unavailable` of `wait`, `gateway` or `fail` for each group; `model.requires` and `model.sources` read from the run spec; `no_model_source`; a `conversation_restart` event. | A test named for each clause of §3f. | 1.4 |
| 1.6 | Model sources, comparison: a report of outcomes by source for one model family, and a draw per subject between the gateway and a harness. | The review data page shows findings, acted-on share, turns and time by source for the same model. | 1.4 |
| 1.7 | **Done** 2027-01-01: a submitted turn is named from the run (id, creation time, turn, jobs already ended), so a worker that stops before the commit finds the job again; a job lost to a strata-models restart is submitted again, up to three in a row. Needs strata-models #434 deployed (an older one ignores the name). | | |
| 1.8 | **Done** 2026-12-31: `RunCode` is offered only where a scope takes the memory, process and CPU limits (`spec/review.md` §2b); elsewhere it is withdrawn and `doctor` says why. | | |
| 1.9 | Four small gaps: write the `outbound_rewrite` event; compare a note by file kind only across pull requests that could show it; give every arm of a group a minimum share so its findings weight does not go stale; the run contract's `urgent` priority, which does not exist here (build it, or narrow the contract in agent-design). | A test for each, or the decision row for `urgent`. | |
| 1.10 | Engine guards to the letter of the design: tool error streaks counted by model response on the same failure; overflow ends `budget_exhausted`; the `unknown` cache-collapse class with the read ratio; the `<subagent_report>` wrapper at the lowest trust. | A test named for each clause. | |
| 1.11 | **Done** 2026-12-31: decisions in agent-design #90 (thinking always sent back, `Dependency` and `RunCode` for every review, `Query` removed, the findings-weighted draw kept), and the code matches them. | | |
| 1.12 | The second-model check of review findings (`spec/review.md` §3a), as an option drawn on a share of pull requests, off by default. | Drawn runs record the check's verdict for each finding. | |
| 1.13 | **Done** 2026-12-31: switch up the ladder, then a new conversation from a summary, else the final turn; no sent result is edited (`spec/tools.md`, "When a conversation nears its model's limit"). Each tier's own ladder comes with 3.4. | | |

### Phase 2: one authoring platform

A Flashtap round, a 3D model, a world or game level and a code change are the same shape: a brief, an author that revises an artifact, checks that code can run, readers that are other models, a pass bound to the exact content, a draft handed to the application that owns it, and a person's verdict there. Rounds and 3D models run on the authoring engine today ([authoring.md](authoring.md)), and each still runs its checks, its review reader and its draft submission in its own code. A person's verdict is already recorded in one place (`src/strataagent/authoring/verdicts.py`), beside the gates and not through them. This phase moves those parts into the engine, with the live kinds as the proof, then adds worlds. The coding use case of the design (Forge) then adds only items 5.1 to 5.3 on top of this phase.

| Item | What | Done when | Needs |
|---|---|---|---|
| 2.1 | **Done** (agent-design #89). In agent-design: amend `spec/keel/tools-and-agents.md` §4j with what a kind takes from the platform (2.2 to 2.10), and rewrite the Forge page so plan and implement are authoring kinds, not scheduled. | The design checker and the strict drift check pass. | |
| 2.2 | Every kind through the queue. Brief inputs become uploaded artifacts, so no brief names a file, and `author` becomes a client of the same path as `submit`. | `POST /api/authoring` takes every registered kind; one code path. | 2.1 |
| 2.3 | Declared checks: a kind lists its checks, where each runs (in process, a sandbox program, a run box command, the owning application over HTTP) and its limits; the engine runs them and stores each result with its candidate. | Round templates and 3D models use declared checks, and a rebuild of ten stored runs of each gives the same gate decisions. | 2.1, 1.8 |
| 2.4 | A reader as a run: a reader may be a template at a version, run as a child, its verdict bound to the candidate's hash. The round review becomes the first. | The round template's review reader is declared by template name; stored readings replay without a model call. | 2.1 |
| 2.5 | Submission as one declared delivery (target, route, idempotency key, retry while `finalizing`), replacing the Flashtap template, Flashtap overlay and Etch submissions. | One module serves all three; a test shows a target that is down leaves the run `finalizing` until the retry lands. | 2.1 |
| 2.6 | A verdict settles the stage (`spec/keel/tools-and-agents.md` §4k clauses 5 and 6): the owning application reports it, from a person or its own check (`by`), and a rejection may send the work back. Not a gate. | A verdict from Flashtap and one from Etch each settle a stage. | 2.5 |
| 2.7 | Revise from a verdict: a reject or an edit with its reason starts a new run from that candidate, with the reason and any edited text as its first reading. | An API route and a button; the new run records the candidate it came from. | 2.1, 2.6 |
| 2.8 | Wants: a run that needs something that does not exist (a picture, a model, a generator fix) proposes it as a spin-off and parks until it arrives, instead of ending `blocked` or `needs_code`. | A round template that wants a picture files a drawing request and resumes when the picture is approved. | 2.1, 1.2 |
| 2.9 | Batches: a set of briefs runs in groups of ten at low priority and stops when a group's failure share passes a limit (the design's campaign). | `submit --batch`, a batch page, a test of the stop. | 2.1, 2.2 |
| 2.10 | Tree artifacts: an artifact may be a set of paths, each a stored blob, hashed as one tree; write and edit work on one path. | A test kind with several files passes write, edit and replay; the live kinds are unchanged. | 2.1 |
| 2.11 | The `game_level` kind: levels for one game, checked by the game's own rules and solver, read by a blind player. | Ten levels of one game authored, checked and submitted as drafts. | 2.3, 2.4, 2.5, a play driver in the game |
| 2.12 | The `world_place` kind: a room or a block of a world model as a tree of files, checked by the world's acceptance tests. | One room authored and drawn in a game. | 2.3, 2.5, 2.10 |
| 2.13 | A reader for 3D models: a second model looks at the rendered views against the brief, on a drawn share of runs. | The approval share with and without the reader is recorded. | 2.4 |
| 2.14 | Retire the duplicate loops: the story and lesson commands move onto their engine kinds, and the two older harnesses go after the same spec has passed through both. The diagram paths stay: the matched comparison in [progress.md](progress.md) was mixed. | `src/strataagent/stories/harness.py` and `src/strataagent/lessons/harness.py` are gone. | |

### Phase 3: the workloads onto the platform

Ends when review, round review and every authoring kind are published templates, started by declared triggers and delivered by sinks.

| Item | What | Done when | Needs |
|---|---|---|---|
| 3.1 | Publish templates at deploy: every template built in code is written to the templates table with a version and a content digest, and each run stores the digest it ran. | The table is not empty; a run page links the version it ran. | |
| 3.2 | Template rules: a published version cannot change or be deleted; one shared base template; params binding (R4). | A test refuses an update of a published version. | 3.1 |
| 3.3 | Saved, versioned tool groups with `:preview`; MCP tool snapshots pinned to a template version. | A changed tool schema refuses a run of the pinned version. | 3.1 |
| 3.4 | A `Deployment` resource holding the tiers, their models and their harness members, in place of the settings strings. | No model name is left in a setting outside the Deployment. | 1.5 |
| 3.5 | Run lifecycle: `provisioning` with a refusal code, `finalizing` and `suspended` in the engine; authoring's own `finalizing` folds in. | Authoring has no status of its own. | 2.5 |
| 3.6 | A triggers table with providers: the GitHub poller, the mention, a schedule, an HTTP request, the submit queue. | Every run names the trigger that started it. | 3.1 |
| 3.7 | Sinks: the review post, the status comment and the submissions of 2.5 become declared deliveries; outbound text becomes a harness check on every rendered body; the "Not read" line. | No workload posts its own result. | 2.5 |
| 3.8 | Declared pipelines for the authoring kinds; pipeline definitions and retry controls in the API. Template retry defaults and budget multipliers remain open and are settled in this item. | The authoring runner starts a pipeline, not a bare run. | 3.1 |
| 3.9 | Ending tools generated from the completion contract, and finishers that run the gates first. | No template writes `Complete`, `AskUser` or `HandOff` by hand. | 3.1 |
| 3.10 | Egress grants of host, methods and paths, with an `egress_refused` event. | A tool call outside its grant is refused and recorded. | |

### Phase 4: memory and telemetry

| Item | What | Done when | Needs |
|---|---|---|---|
| 4.1 | A run store for each pipeline run with the four built-in tools (`spec/keel/memory.md` §16k step 1), used first by authoring retries and follow-up reviews. | A second attempt reads the first one's notes. | 3.8 |
| 4.2 | Validation and version history (step 2), before any store outlives a run. | A bad note is refused; every change has a version. | 4.1 |
| 4.3 | Learnings onto stores: a candidate learning becomes a proposal to a tool group store, and the promote and reject screen becomes the moderation queue. Problem reports stay a separate channel for people. | No promoted learning is pasted into a prompt by hand. | 4.2 |
| 4.4 | The episodic layer with search over transcripts, then consolidation under the staged-copy rules. | A run finds an earlier run's transcript by keyword. | 4.3 |
| 4.5 | Telemetry step 1 (`spec/keel/telemetry.md` §17n): the exporter beside the run events, the pinned mapping, trace context passed on, content off. | One export backend receives spans for a live review. | |
| 4.6 | Telemetry steps 2 to 4: transcripts and scores (judge verdicts, acted-on findings, a person's verdicts), then cost by source, metrics and loop alerts. | The thinking, ability and arm reports are views of one score table. | 4.5, 2.6 |

### Phase 5: later use cases

Not scheduled; each starts when the owner asks.

| Item | What | Reuses | Needs |
|---|---|---|---|
| 5.1 | A writable workspace: a checkout as a tree artifact with a write scope and a one-writer lease; each commit is a candidate. Sub-agent workspace modes come with it. | 2.10, the review's exact-head checkout and run box | 1.8, 2.10 |
| 5.2 | The `code_change` kind: checks are the repository's named checks in the run box; the reader is the existing reviewer over the working diff; the submission is a pull request opened by the pipeline, never by the author; the verdict is the merge. | The parts named under Needs | 2.3, 2.4, 2.5, 2.6, 5.1 |
| 5.3 | The `plan` kind: a plan is an authored brief, and the edge to the work is gated on the plan's hash. | 2.6 | 2.6 |
| 5.4 | Lens: data questions over a warehouse, every figure citing its query and row count. The query DSL extensions (`spec/keel/query-dsl.md` §19: metric definitions, joins, the query as provenance) are built with it. | 4.1 | Owner's decision |
| 5.5 | Views, skills served by MCP servers, MCP events. | 3.3 | A use that asks for one |
| 5.6 | More than one person: principals, delegations, permissions. | | A second person who must run or approve work |

Fixing what a review found is 2.7 on a `code_change`, and a campaign is 2.9 over `code_change` briefs; neither needs an item of its own.

## Done

- [x] **M0 rename & bootstrap**: rename `python-app-template` -> `strata-agent` (`src/strataagent/`, `./strata-agent`, `STRATA_AGENT_*`, `strataagent` DB schema), record the Keel Core + `strata-models` + vectorisation brief in `docs/overview.md` and `docs/implementation-plan.md`, keep full CI gate green.
- [x] **M1 `strata-models` chat & batch seam** (in `strata-models`): extended `claude-api` (`runtimes/claude.py`, `runtimes/cloud.py`, `models.toml`) to accept multi-turn `messages`, vision data-URI blocks, `tools`, `tool_choice`, and `cache_control` sharing both direct calls and `batches.py`; exposed OpenAI-compatible `POST /v1/chat/completions` for `priority="high"` and wired `strata-agent`'s `StrataModelsClient.submit_async` to `POST /api/jobs/bulk` for `priority="normal"|"low"` batch waves.
- [x] **M2 Keel Core backend & UI** (in `strata-agent`):
  - [x] **M2a Data model & artifact store**: `templates`, `runs`, `run_events`, `artifacts`, `pipeline_runs` tables + Alembic migration; SHA-256 content-addressed artifact store (`artifacts.py`).
  - [x] **M2b Tool surface & LLM client**: typed tool registry, `ToolGroup` grants/arg overrides, tolerant parsing, deterministic completion checks (`tools.py`); `LlmClient` protocol + `StrataModelsClient` (sync `/v1/chat/completions` + async `chat` job submit/poll) + prompt-cache collapse detector (`llm.py`).
  - [x] **M2c Resumable Turn Engine & Pipelines**: state machine supporting sync/streaming (`high`) and parked/batched (`normal`/`low`) turns, turn/token/spend budgets, trailing-batch overflow stubbing, `PatchToolCalls` repair, frozen-criteria completion gate, isolated/forked subagents (`engine.py`), and deterministic + LLM stage wiring (`pipelines.py`).
  - [x] **M2d API, CLI & UI**: replaced template greetings endpoints/screens with Keel Core routes (`/api/templates`, `/api/runs`, `/api/runs/{id}/events`, `/api/runs/{id}/trace`, `/api/artifacts/{sha256}`), CLI (`run`, `runs`, `trace`, `templates`), and `strata-react` Runs / Run Detail / Templates / System / Settings screens.
- [x] **M3 Vectorisation workbench** (first workload, see [agentic-vectorisation-research-spec.md](../agentic-vectorisation-research-spec.md)):
  - [x] **M3a Phases 0–1**: corpus manifest & 6 synthetic known-vector fixtures (`corpus.py`), untrusted SVG validator & complexity analyser (`svg_guard.py`), deterministic `resvg-py` renderer (`render.py`), pixel/geometric/complexity metrics + signed residual diff (`metrics.py`), interchangeable baseline adapters for VTracer, Potrace, AutoTrace, Inkvec (`backends.py`), Keel `PipelineRun` sweep runner + Pareto frontier (`sweep.py`), DB migration (`vector_items`, `vector_candidates`), API/CLI, and `strata-react` Comparison Gallery (`VectoriseScreen`, `VectoriseDetailScreen` with `<Compare>` including Ink Match).
  - [x] **M3b Phase 2**: versioned `SceneGraph` + deterministic SVG compiler (`scene.py`), 8-connected region proposals + competing geometric fitters (line, circle/ring, rect/frame, local contour fallback) (`fitters.py`), selective residual classifier (`residuals.py`), and Arm B deterministic hybrid controller (`arm_b.py`) registered as `ArmBAdapter` (`arm_b:clean|facsimile|abstract`) in sweeps and the Comparison Gallery.
  - [x] **M3c Phase 6**: agentic vectorisation harness (`agent_harness.py`) wiring direct (`arm_c_haiku_direct`, `arm_d_opus_direct`) and full candidate/feedback (`arm_g_haiku_harness`, `arm_h_opus_harness`) Keel `ToolGroup`s with visual `image_refs`, optimistic versioned commits, rollback, best-state retention, batch parking (`priority="low"`), `PilotReport`, `/api/vectorise/items/{id}/agent`, `/api/vectorise/report`, and `strata-agent vectorise agent|report`.

- [x] **First human gate**: a vectorisation candidate produced with `require_approval` opens an edge approval on the SVG digest. Approve or reject it in the comparison gallery. Approval records that digest as the pipeline output.
- [x] **Clarify gate** (agent-design first gate slice): `AskUser` (granted per run with `ask_user`) opens one clarify gate and parks the run as `waiting_human` with no model call; the run page shows the question, and a reply bound to the question's digest resumes the same run with the answer as its next message. Expires after 7 days and blocks the run. See `clarify.py`. Second slice, `approve_action`: `AskUser kind=approve` names one action (operation, target, steps, staged paths) and asks a yes or no with fixed Approve and Decline options. A yes with no note ends the asking run and starts a fresh child run that holds the original task and the action but not the transcript; a decline, a note or a conditional yes resumes the asking run. Staged files written `artifact://<sha256>` are hashed from their stored bytes, and a yes over files that changed is refused and asked again (`approval_inputs_changed`). A pipeline stage may ask too: the execute run takes the stage's place (`pipelines.replace_attempt`). Third slice, channels (`channels.py`): `RunSpec.channel` (`owner/repo#N`, `run --channel`) also posts the question as a PR conversation comment and reads replies after it; a reply from the review `tag_allow` list (default the repository owner) answers, another human's is kept and handed over beside it, a bot's is ignored. Fourth, principal sets (`principals.py`: `answerable_by`, `requested_by`, resolved when a reply arrives), a `ui` audit row for run-page answers, the outcome posted back on the thread, and replies to closed gates kept without acting. One gate resource (`gate_api.py`, `GET/POST /api/gates...`) lists, answers and cancels all three kinds (clarify and approve-action questions, vectorisation edge approvals and spin-off approvals). Open: a second channel type, posting spin-off approvals on a channel, and edge approvals from other templates. Spin-off slice (built): a template declares `spinoffs` and `continuations`; a run proposes follow-on work in `Complete(spun_off=[...])`, the harness files each as a child pipeline run (`spinoffs.py`, `continuations.py`), and an approval edge opens a `spinoff_approval` gate (answered at the run page or `/api/gates`, bound to the proposal digest).
- [x] **MCP task outcomes**: park on an acknowledged handle, resume polling after worker restart, and distinguish a lost or expired handle from a confirmed failure.
- [x] **Pipeline task retry recovery**: an explicit `retry_interrupted_stage` call parks the new agent stage attempt on its inherited MCP handle. An expired handle, or one the server no longer recognises, blocks the stage before the model can submit work. An attempt that saved no handle rolls back and `retry_interrupted_stage` raises `ValueError`; the pipeline status does not change, so callers handle that exception.
- [x] **Pipeline retry policy**: Python agent stages can set `retry=RetryPolicy(max_attempts=2)`. The initial run counts toward the cap. Add `failed` to `on` to retry a genuine failure. A retry follows its inherited MCP handle and blocks after two interruptions at the same tool and arguments.
- [x] **Authoring mechanisms across all SVG agent work** (2026-12-20): atomic revision/candidate lineage, selected tool groups, deterministic baseline starters, `same` and repeated-complaint recovery, region/proposal replay and existing corpus approvals, with strict typing and paired tests on a real fitted candidate. No multi-corpus quality claim follows from code sharing.
- [x] **Unify vector execution on authoring**: the private synchronous legacy driver is retired after matching its fitted SVG, foreground IoU and segment count against authoring, and checking rollback, delegation and approval recovery on both paths. Historical vector runs retain their established rebuild and approval interfaces.
- [x] **Crash-safe domain finalization**: `runner.py` commits `finalizing` before a domain finalizer and only then commits the terminal authoring status. `agent_harness.py` treats a gate tied to the exact originating run/pipeline as proof of its existing recording, so worker recovery doesn't reopen human approval or duplicate a vector result.
