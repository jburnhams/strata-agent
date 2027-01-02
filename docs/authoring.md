# One authoring engine, a kind for each artifact

Status: **shared revision, selected tool groups and replay mechanisms built for nine kinds** (2026-12-21): universal round template (`round_template`), legacy round spec (`round_spec`), lesson, story, SVG-source diagram, structured-shape diagram, redraw, direct SVG vectorisation and scene-candidate vectorisation. Agent-design §4j, amended for this practical consolidation, is the contract. The invariant is the durable lifecycle, not a mandatory tool roster, model-judge style or edit language. The diagram-first session and vector legacy path remain available for comparison; redraw pixel tools come from the shared `redraw/pixeltools.py` library, not the deleted harness. Domain tools are reused rather than rewritten.

## What is the same today, and what is copied

`stories/harness.py` (637 lines) and `lessons/harness.py` (713) have the same skeleton, written twice:

- a **session** holding the spec, the current artifact, a version counter, the latest `Reading` (a hash, `ok`, detail) of each check and the last text that passed;
- `text_hash`, `gate()` (what still stands in the way of `done`, with the rule "a reading counts only for the hash it was made on"), `record_if_passed()`;
- a **tool group**: write the whole artifact, patch it by exact replacement, `check`, `judge`, `sanity`, capped counts, the Keel built-ins, `Complete` behind the gate;
- `rebuild_session` from the ledger (changes replayed, readings put back against the text they were made on);
- `run_*`: models passed in (one model may fill every role), a high-priority synchronous run, the result stored as an artifact when something passed;
- a CLI command (`strata-agent lesson` loops over specs; `strata-agent story` runs one).

`redraw/` and `diagrams/` share the skeleton but differ in one thing the engine has to hold: they use a **keep-or-revert** judge, not a gate. Their session (`apply_judgement`) keeps an *approved* drawing, and a pairwise judgement of the working one against it either promotes the working drawing or puts the approved one back; there is a single judge (author and judge differ, nothing more), and `Complete` is checked against the approved drawing. They also give the judge images and patch shapes or SVG source. So a kind declares its **judgement mode**: `gate` (stories, lessons: every reader must have passed this exact hash) or `keep_revert` (drawings: one pairwise judge decides which version is the approved one; the gate then holds the approved version's code checks and last verdict). Both modes keep every candidate.

What really differs, and so belongs in a kind: the spec, the artifact and its patch, the code checks, each reader's rubric and evidence, extra layers (a story's structure reading), the limits on calls, and adoption.

## The engine

```
strataagent/authoring/
  kind.py       the Kind protocol and the readers' shapes
  session.py    the generic session: artifact, hash, readings, gate, passed
  tools.py      the generic tool group built from a Kind
  runner.py     run_authoring(kind, brief): models rule, engine run, result, candidates
  candidates.py the candidate table and its queries

  kinds/        round_template, round_spec (legacy), lesson, story, diagram_svg,
                diagram_shapes, redraw, vectorise_svg (direct submission),
                vectorise_scene (regions and fitted candidates)

```

A **Kind** supplies (all plain functions or small dataclasses; the harness never imports a kind by name):

| Part | What it is |
|---|---|
| `name`, `system_prompt`, `criteria` / `criteria_for` | artifact identity and instructions; the prompt ends with `no_hiding(...)`, which forbids editing a fault out of sight and asks for `blocked` with the list of what is left; runner can preserve a legacy template name such as an original vector arm |
| `artifact_schema`, `canonical`, `shape_problems` | what an artifact looks like, what its stable text hash is, and what is structurally refused; `starter` is optional rather than a mandatory `empty()` |
| `patch_schema`, `apply_patch` | how a change applies atomically: exact replacement for text kinds, structured shape/part operations for others; domain operations beyond generic write/edit go through the selected `ToolBinding` |
| `code_checks(brief, artifact)` | the computed layer: `[(where, message)]` |
| `readers` | `Reader(name, model_key, run, passes, max_calls, sources, wants_context, repeat_reask, complaints, as_run)`; `judge` and `sanity` are only some examples. `ReaderContext` gives artifact/tool context, the run's model client and any repeated complaint, while replay reconstructs its reading rather than asking again |
| `score(brief, artifact, readings)` | the numbers a candidate is ranked by: a computed half and a judged half; the best total is a proposal only |
| `starter`, `starter_name` | the optional deterministic first artifact and its recorded origin; `prepare_session` supplies DB-backed source/region/domain state through ToolContext |
| `extra_tools` | kind-selected `ToolBinding`s (`ToolSpec`, replay declaration and group); only deterministic mutators are replayed. Explicit `replay_recorded` handlers restore a recorded model-driven operation without invoking its child model again |
| `record_result` | existing application recording on terminal completion (vector corpus + approval); adoption and any external effect remain on their established authorised path, not an agent-defined `adopt` step |
| `prepare_session` | bootstrap the domain and selected tools through the actual run/db/artifact context; required before binding for vectorisation |
| `write_tool`, `edit_tool` | optional generic whole-write or patch: direct SVG uses `submit_svg`, fitted scenes use candidate replacement instead of a forced textual patch |

**A reader that is a run** (agent-design §4k clause 3) declares `as_run=RunReader(template, version, why, max_cost_usd, max_tokens_in)`; the round review is the one built (`round-review.review`, on both round kinds). Its run is a child of the author's, its record names the child run, the template and version and the digest of the text it read, and a rebuild applies the stored verdict and refuses one whose digest is another text's. Its spend is charged to the author run's ledger from room of its own (`reader_cost_usd`, `reader_tokens_in`: one more than `max_calls` readings), so the author's own limits are unchanged; its turns count against its own limit only. The round review's second-model looks and solves are direct model calls, not runs, and are not in the ledger.

The engine enforces what is not a kind's choice: the models are passed to `run_authoring(kind, brief, models)` (`models` names the author and each reader's model, from the settings the kind names; they are not part of the brief, which the models see), and one model may fill every role (the author and each reader have different prompts, so they are not the same check; `run_authoring` only refuses a role with no model); `Complete(done)` is refused unless the code checks find nothing and every reader has read the exact current hash and passed it; the result is the last text that passed, stored as a draft artifact; a restarted run rebuilds from the ledger and does not ask a reader twice; the author may use a **scripted edit loop** instead of free tool use (`best_of_n`: one draft, at most N edits, each from the best candidate, told its weakest score categories), which writes the same candidate rows.

## Consolidation and proof: starter, atomic revision and recovery

`Session.set_artifact` is the shared atomic revision seam. All successful write/edit and selected domain mutations converge there, producing one candidate with a parent, canonical digest, operation/arguments and code problems. `ToolGroup.get_spec` resolves task tool definitions for adapters; `ToolBinding`s record the selected group names in `RunSpec.context.tool_groups`. A changed configuration refuses worker replay.

`Kind.prepare_session` runs before binding with a real DB session and artifact root; a vector baseline supplies its source, fitted region catalogue and proposals so they are not inferred from an SVG render. A deterministic `starter` becomes an initial candidate whose origin is explicit. Read-only operations need no replay. Deterministic mutations declare it, and must restore auxiliary state deterministically through the real handlers. Second-model readers and delegated child models are never paid for again during rebuild; `finding`, `finding_repeats` and `reader_call_count` preserve that history. Finalization is durable, not a status flag written optimistically. `record_result` runs while the saved row is `finalizing`, with that pending marker committed before domain helpers commit their own artifacts or approval records; only a successful callback moves the saved row to its terminal status. A worker can therefore rebuild and retry after failure. A gate tied to the exact originating run and pipeline proves that vector recording already reached approval: a completed or human-decided gate is not reopened, and its recorded candidate is preserved instead of duplicated.

A reader that names one worst part (a drawing judge) has one complaint; a reader that lists its reasons (the round review and its sanity check, the story and lesson judges) declares `complaints=complaints_of(<its passes>)`, and each reason is followed on its own from reading to reading, so one that stands while others come and go is noticed. From the second time the author is told that it keeps coming back, and from the third a `blocked` ending is recorded as stalled on it. The match is by words, so a model that rewords a complaint fully starts it again; a reading that did not finish counts for nothing: it adds no complaint and clears none.

With `repeat_reask`, a repeated complaint triggers one considered re-ask and then lets a subsequent matching complaint permit a blocked, stalled outcome. The redraw kind forwards that raw complaint to its legacy judge, whose own single formatting step supplies the reconsidering instruction in both ordered calls; it does not receive a pre-formatted wrapper. `same` with good-enough preserves the approved candidate's completion evidence despite a revert; a worse or unverified result cannot remove it. Equivalent outcome preservation and replay are tested directly, not only by type inspection. A selected model or model-spawning tool is never replayed silently.

A failed sandbox program's undo restores the actual `Session.state` mapping, rather than writing a nonexistent runtime attribute. The task-state undo is extracted as `_code_undo`, so its record/candidate/approval/cache guarantees are tested without requiring a hosted interpreter. The existing host-function integration test also exercises an actual failing program and checks that artifact, version and kind-local state remain unchanged. Rebuild and replay use the same selected `ToolContext` rather than reconstructing an equivalent context partway through.

### SVG-specific groups

- `authoring/svg_tools.py` adapts the SVG-source and structured-shape handlers and composes the shared redraw pixel tools. `diagram_shapes` uses `strata_python.svg.Drawing`, compiles it for the reviewing second model, and reuses the original structural checks.
- Raw SVG keeps `get_svg`, `list_parts`, `set_part`, `remove_part`, `render`, `compare`, `lint` and `measure`; structured diagrams keep their shape operations. Selection is a tool-group choice, not an experimental-profile switch forced on all kinds.
- Reference redraw includes `colours`, `sample_colour`, `set_white_point`, `trace_pattern`, `fit_lattice`, `trace_parts`, `compare` and `check_positions`. Existing colour correction and tracing state survives worker recovery through the real task code.
- Optional SVG model groups are `draw_section` and `specialist_part`. A section is reconstructed from its recorded parts, not another child run. **[Correction after review]:** a successful section stores the complete validated `applied` groups as a `tool_output` artifact tied to that exact tool and originating run. Replay uses that structured artifact when present rather than the engine’s bounded event text; a truncated event whose full result was never retained cannot be replayed safely and fails explicitly. Its empty-drawing fallback uses the diagram kind's filtered brief decoder, preserving private tool-selection/source metadata while keeping it out of the diagram schema and returning validation errors as tool results rather than escaping exceptions. `specialist_part` uses the existing strata-models role and `specialist.fit` to return a single fitted part without changing the artifact; an ordinary deterministic `set_part` then records the change. Neither operation invokes a model during replay. These groups are explicit selections, not replacements for the evaluated default SVG-source profile. Unknown group names fail before any model call.
- `vectorise_svg` exposes `submit_svg`; `vectorise_scene` keeps inspection, regions, fitted candidates, residuals, splits, hatching, deterministic controllers and rollback. Both keep corpus metrics and the old approval mechanism. Numerical selection is labelled metric-best, not a second-model approval. An explicit arm-specific model wins as supplied by the runner; without one, the vector kind falls back to the canonical legacy arm model rather than duplicating its model id.

The private legacy vector runner was removed after comparisons of a real fitted candidate, rollback and read-only delegation, and batched approval recovery. Existing historical vector runs keep their established rebuild and approval paths. Read-only sub-agents still delegate through the model service, without replaying those calls. Other experimental diagram profiles still follow their measurements; availability is not default adoption.

## Remaining proof work

This pass is not a claim of universal parity or quality improvement. Original text-task and diagram entry points remain live; the old redraw harness is already retired upstream (#186) and is not restored. Before another loop retires, measure whichever changes matter for its kind (approval/status, restart/recovery, turns and cost), rather than creating an exhaustive benchmark matrix for a mechanical refactor. `diagram-arms ... --arms svg:direct_xml,author_svg` now supplies that paired SVG-source comparison with the existing fidelity and whole-tree cost reporting; both live execution and `diagram-report` use persisted candidates and readings without another model call. The first 30-brief × two-repeat × two-arm result is recorded in `docs/progress.md`: shared completion was higher and hard-tier tokens lower, but median paired fidelity was slightly negative and both prompt/tool surfaces changed as well as the lifecycle. Original diagrams remain live; nothing retires on that mixed result. Many tests exercise real PIL/SVG renders, real fitters, SQLite and the worker, while other text kinds still need their own matched comparisons rather than inheriting the SVG result.


New to this repo. Flashtap's database already has the shape for stories (`stories`, `story_candidates`, `story_scores`, `story_runs`, `story_marks`, recorded by Flashtap from `stories.best_of_n`); `strata-agent` records no candidates today, and its story and lesson runs keep only the last passing text. The tables below are the kind-neutral version, in strata-agent's database:

- `authoring_runs`: id, kind, brief hash and brief, models, status, cost, started and finished.
- `authoring_candidates`: id, run, parent candidate, version, artifact (JSON), artifact hash, the patch that made it, `produced_by` (author write, author patch, scripted edit), created.
- `authoring_readings`: candidate, reader name, ok, detail JSON, model, cost. A rescore reuses a stored reading.
- `authoring_scores`: candidate, category, value, computed or judged.
- `authoring_choice`: run, the proposed candidate (best total), the one a person chose, who, when, and what adopting did.

Flashtap's `stories*` tables stay as they are; they are Flashtap's. The Story kind, when ported, writes `authoring_*` rows and Flashtap reads them or keeps its own copy.

## A person's verdict

Passing every check says the readers were satisfied, not that the work was used. `authoring_verdicts` (`authoring/verdicts.py`) keeps what a person made of a version: `approved`, `edited` or `rejected`, a quick **reason** (`incorrect`, `unclear`, `too_hard`, `too_easy`, `looks_wrong`, `off_brief`, `not_needed`, `other`; required for an edit or a rejection) and an optional **note** in their own words. The reasons are the same for every kind so they can be counted together. Rows are only added and the newest stands; it also sets the chosen version in `authoring_choices` (a rejection clears it). An edit may carry `final_text`, the text as it was used, and the run page then shows what changed.

It is given on the authoring run's page, or sent by the app the work is approved in:

- Flashtap: `POST /api/authoring/{authoring_run_id}/verdicts` with `{verdict, reason, note, final_text, request_id, version, source: "flashtap"}`. The id is the `author_run_id` strata-agent sent with the draft (unless the brief named its own); `version` may be left out for the one that passed.
- Etch: `POST /api/etch/drawings/{id}/verdict` with `{verdict, reason, note, final_text, request_id, svg_sha256}` (the hash of the picture that was judged) and the bearer token of its other calls.

Sending the newest verdict again adds nothing. Send a `request_id` (up to 64 characters, made once per decision) as well: with it a retry is known however late it comes, so it never overrules what someone said in between. The general route takes the source `app` or `flashtap` only; `etch` is set by its own route, which checks the token. Nothing reads the verdicts to change a run yet: they are the evidence for which kinds and readers to trust.

## Universal round template (`round_template`, Phase 4B)

`authoring/kinds/round_template.py` supersedes the legacy TOML-only `round_spec` kind for Flashtap authoring while keeping `round_spec` registered so historical runs stay readable and replayable. `strata-agent` never imports Flashtap; all interaction uses HTTP or the Flashtap CLI:

- **Brief.** `{template_id, request?, base_template?, note?, skills?, verify_seeds?, review_seeds?, author_run_id?}` (`mode` is accepted as a legacy alias for `template_id`). Pass `--flashtap-url URL` on `strata-agent author` (or `FLASHTAP_URL`) to route capabilities, verify, and draft submission over HTTP without exposing the endpoint in the model-visible brief.
- **Artifact & patch.** Full `RoundTemplate` JSON object (`schema_version = 1`), edited by exact text replacement (`{"changes": [{"before", "after"}]}`) over canonical `indent=2, sort_keys=True` JSON or rewritten whole.
- **Sources & capabilities.** `kind_sources` fetches `GET /api/v1/templates/capabilities` (or `flashtap templates capabilities --json`) and stores it as the `capabilities` artifact so the author reads all registered generators, `ParamsModel`/`DataModel`/`ExtensionsModel` schemas, `allowed_mechanics`, `allowed_scoring`, `placeholders` (when supplied), `input_sources`, and pinned `snapshots` via `Read`/`Grep`. When available, `flashtap kinds sources --template-file <json>` (for `base_template`) or `flashtap kinds sources <template_id>` (DB fallback) supplies `kind-dossier` and `word-table`; a brand-new template id absent from Flashtap's DB gets an example template and, when the brief has `skills` (curriculum skill ids, or `{id}` records), their dossier from `flashtap kinds sources --skill <id>`: description, band, curriculum text and the misconception ids `traps` accepts.
- **Code checks.** Runs `POST /api/v1/templates/verify` (or `flashtap templates verify --file <json> --mode draft --seeds 200 --json`) on every edit turn. Every `severity == "error"` issue blocks completion and surfaces `stage:code`, JSON Pointer `path`, optional `step`/`seed`, `message`, and `hint`; warnings are forwarded to human reviewers without blocking drafts.
- **Review & sanity.** Builds a DB-backed kit with `flashtap kinds kit --template-file <json>` (or `--template <id>@<version>` helper), loads the draft into a throwaway `FLASHTAP_HOME` via `flashtap templates save` (no `FLASHTAP_SPEC_FILES`), starts `flashtap serve`, runs `web/scripts/review-shots.mjs` (consuming render-check findings from `render-checks.json` or `kit.json`), and runs blind `round-review`. Blocking render-check issues (`error`, `blocker`, `major`) fail `review_passes` alongside non-advisory blocking findings.
- **Draft submission.** When a `flashtap_url` is configured, `record_result` idempotently posts passing drafts via `POST /api/v1/templates/{id}/versions` with `author="strata-agent"`, `author_run_id`, `note`, and `review_summary`, records a `round_template_submission` artifact, and writes `AuthoringChoice.adoption`. Human promotion to `live` happens on Flashtap `/kinds` (replacing `adopt.py` regex bumps).

## Legacy kind: a round spec (`round_spec`)

The brief says what the round is for (skill, level range, what a child does) and which pool and board it may use (`flashtap.specs`: pools, `pick_picture` shape); the artifact is one `specs/<mode>.toml`; the patch is exact replacement on that file. It cannot invent a pool or a board: when the brief needs one, the author says so and the run ends `needs_code`.

- **Code checks.** The file loads (`specs.PickSpec`), the pool, shape and distractor exist, every template names only fields the pool gives, and a sweep of 1000 seeds at every step finds exactly one right tile, no wrong tile that also fits the question (the same content check the first-sound kinds use), a spread of answers, and wording that fits the step. The sweep is Flashtap's code, run by `flashtap kinds check <spec>`, called by the kind.
- **Judge.** The round review: Flashtap makes a kit from the candidate (`flashtap kinds kit`), screenshots it, and the round-review reader (its model from `round_review_model`, Haiku while Jonathan's rule stands; see `docs/round-review.md`) reads rounds, attempts them and has a second model solve them blind. Its findings are the reading.
- **Sanity.** A third model reads the prompts and feedback lines for a five-year-old: clear, kind, no hint of the answer in the printed prompt, wrong-tap lines that teach.
- **Adoption.** A pull request in Flashtap: the file, a template version bump, a re-recorded parity fixture and a changelog line. A person merges it.

The kind needs a way to run Flashtap's code on a candidate that is not yet in the repo: `flashtap kinds check --spec FILE` and `flashtap kinds kit --spec FILE`, which load a spec from a path. That is a small Flashtap change, and the only Flashtap change the engine needs.

## Build order

1. **This note, and agent-design §4j.** (here)
2. `authoring/` with `session`, `tools`, `runner`, `candidates` and a fake kind in tests; the existing harnesses untouched. Migration for the five tables.
3. The Round spec kind, with `flashtap kinds check/kit --spec`; one live run on an existing spec (start from Matching with a deliberately damaged file and see whether the edit loop repairs it), then a brief for a new kind built from existing pools.
4. A page in the strata-agent UI beside `/round-reviews`: candidates, readings, scores, the proposed one and a person's verdict (built, see "A person's verdict").
5. Port **Story**, then **Lesson**, one at a time, each with a test that the old and new harness give the same gate decisions on recorded runs, and only then retire the old harness. Diagrams and redraw last (they add the render step).

## Not decided

- How Flashtap's `story_*` tables relate to `authoring_*`: decided when Story is ported.
- Whether the scripted edit loop is the default for a kind or an arm to compare (the story work has the fixed loop and the agent; the round-spec runs can measure both, with the candidate table as the record).
- A calibration set for the round-spec judge (agent-design `eval.md` rule 3): the round reviews of 2026-12-17 and the faults they found are a start.

## Sources: what the work may be checked against

A kind may name **sources**: supporting material from another repository that the work can legitimately be checked against, as precise as the work needs and no more (a kind says which, in `Kind.sources(brief)`; a round spec asks Flashtap, `flashtap kinds sources MODE`, which owns the data). The harness stores each as an artifact (`authoring_source`, with the repo and command it came from) and names it in the author's first message with why it is relevant, its size and its `artifact://` ref; the author reads it with the built-in `Read` and `Grep`, so there is no tool of its own. A reader is given the sources it names (`Reader.sources`) in its brief as `_sources`, the text itself, because a reader that is one model call has no tools. The run's context records each source's name and sha256, so a run says what it was checked against. Nothing is a source by default.

Round spec: the `kind-dossier` (the kind's skills with what the programmes say of each, its step ladder) goes to the author and the sanity reader; the `word-table` (every word the kind can draw up to the highest level its steps open, with category, level and where the word turns up) to the author, the sanity reader and the round review.

## Second kind: a lesson

`authoring/kinds/lesson.py` expresses the lesson task (`strataagent.lessons.harness`) as a kind: the brief is the lesson spec, the artifact the lesson JSON, a patch exact replacement in that JSON text. It adds no judgement of its own: the code checks (`harness.code_problems`), the curriculum judge and the sanity reader are the lesson task's own functions and pass rules, so a lesson passes here when it passes there (the judge's coverage check runs in the reader, and `status` must be `draft`). One model may fill author, judge and sanity (the engine rule). The lesson task stays the live path until a run of this kind has produced lessons that pass its gate on real specs (`strata-agent author lesson SPEC.json --models author=... judge=... sanity=...`); only then does the lesson task become a thin wrapper over the engine. The old task's stored runs were not kept (they ran in per-run homes), so there is nothing to replay: the test is a live run of the same spec through both.

## Third kind: a story

`authoring/kinds/story.py` expresses the story task (`strataagent.stories.harness`) the same way: brief = the story spec, artifact = the story JSON, a patch = the task's own `edit_story` (exact replacements with `where`, plus evidence updates). Four checks as before: the code checks, the blind judge (its gate, no blocker and every answer as the key, is applied in the reader because a pass rule sees only the verdict), the sanity reader and the structure reader (a cheap fixed role, no model of its own, 0.9 or more). One model may fill author, judge and sanity. The story task stays the live path until a run of this kind has produced stories that pass its gate on real specs.

## Fourth kind: a diagram (SVG)

`authoring/kinds/diagram_svg.py` is the svg arm of the diagram task in its plainest profile (`direct_xml`): the brief is the task's `DiagramBrief`, the artifact `{"svg": text}`, a patch exact replacements (`svgsource.patch`), the code checks `svgsource.check_source` (palette, words, labels, text layout, universal findings, every element and relation), and the judge the task's own **reviewing** judge (`diagrams.review.review_step`: a read-only child run with both sources, the diff, the code's measurements, both renders and tools to look closer; it left 0 of 47 judgements unverified where the pairwise judge left 13 of 65, eval 2026-12-19) in **keep-revert** mode: the approved drawing comes back when the step is not better. A relation that held in the approved drawing and no longer does is reverted without asking a judge. The optional tool groups are described above: part-wise editing and section/specialist profiles, and the drawn code-mode option. Availability is not a default recommendation: existing evaluations rejected some of those profiles, while the mechanisms remain available for real-task experimentation.

Three **generic engine additions** came with it (any kind may use them): `Kind.criteria_for(brief)` (the acceptance criteria depend on the brief: a diagram's are its requirements), `Kind.render(brief, artifact)` (the artifact as a picture, shown to the author after every `write` and `edit` as an artifact ref it can open with `InspectImage`), and `Reader.wants_context` (the reader is given a `ReaderContext`: the author's tool context and the run's model client, so a judge can store pictures and spawn child runs).

## Fifth kind: a redraw


`author redraw BRIEF.json`: the redraw task (docs/still-redraw.md) in its plainest profile as a keep-revert kind. The brief is `{image, brief, criteria, background}`; `image` is a file you name, which `author` and `submit` upload (the run records its `artifact://` reference, never the picture, so a private still stays out of repositories) and is shown to the author at the start (the generic `Kind.reference`, stored as an artifact and passed as the run's first image). The artifact is `{"shapes": [...]}` (the shapes of `strata_python.svg.Drawing`, sized as the picture, labels as `text` shapes drawn in the bundled font: a render draws a label only in a font file it is given, and without one the label was silently blank); a patch is `{add, edit, remove}`; the code check is that the drawing renders; the judge is the task's own pairwise judge in both orders (`redraw.judge.judge_step`, models `author` and `judge`, defaults `redraw_model` and `redraw_judge_model`). The pixel tools of the old redraw task are the kind's own tools (`Kind.extra_tools`, `redraw/pixeltools.py`): `colours`, `sample_colour`, `set_white_point`, `trace_parts`, `trace_pattern`, `fit_lattice`, `list_shapes`, `compare`, `check_positions`; the ones that change the drawing (`set_white_point`, `trace_parts`, `trace_pattern`, `check_positions`) set it on the session like a `write` and are replayed on a rebuild (`Kind.replayed_tools`). The old task (`strata-agent redraw`, `redraw/harness.py`) was removed on 2026-12-20; its after-run retrospective was not ported (`strata-agent retrospective RUN_ID` is generic and still runs on any run).


## Code mode (a drawn option)

On a proportion of runs the author also gets `run_python`: a sandbox where `artifact()`, `brief()`, `problems()`, `write(artifact)` and `edit(patch)` are host functions, so it can inspect and change the work in code. The setting `authoring_code_mode` is `off`, `python`, or alternatives like `off|python` (the default), drawn per run with equal chance and recorded in the run's context as `code_mode`, like the review options. A rebuilt run keeps its mode and replays `run_python` calls. It shows which tools an author would like, and runs with and without it can be compared over time. `round_template` and `round_spec` always have `ReportProblem` (`Kind.report_faults`), and are told to report each fault in code that they cannot fix; `strata-agent problems` lists them. For other kinds it is offered to a share of runs, the setting `authoring_report_problem_share` (a percentage, default 15), drawn per run and recorded as `report_problem`; it was in every run before. CLI: `author ... --code-mode off|python`.

To limit a run's time use `author ... --max-minutes N` (`RunBudgets.max_seconds`) rather than killing the process: at the limit the run gets a final turn to write up. A model call already in progress is not cut short.

## The Authoring page

`/authoring` lists the runs and `/authoring/:id` shows one: the brief, the models, the sources it was checked against, and every version with its text, the diff from its parent and each reader's summary and problems (`src/strataagent/authoring/saved.py`; read only). Passing `round_template` runs pull their starting revision directly from `GET /api/v1/templates/{id}` (supporting `live`, `latest`, or an explicit `--version` selector, recording `starting_revision` provenance in persisted metadata while hiding `source_url` from the model prompt) and save drafts to Flashtap via `POST /api/v1/templates/{id}/versions` when `--flashtap-url` / `FLASHTAP_URL` is configured; a person promotes them to `live` on Flashtap `/kinds` (legacy `round_spec` runs were adopted by hand with `flashtap kinds adopt`). Passing `story` and `lesson` runs likewise submit drafts idempotently to `POST /api/v1/overlays/{id}/versions` (sending `idempotency_key` for server-side deduplication) when `FLASHTAP_URL` is configured (`src/strataagent/authoring/kinds/overlay_submit.py`); upgrade all queue workers before enabling `FLASHTAP_URL` so older workers do not finalize passing runs without submitting overlays.

An ending that is not `done` carries one reason class (agent-design §4k clause 8; `authoring/endings.py`): `source_fault`, `wanted`, `readers_disagree`, `check_could_not_run`, `limit`, `harness_fault` or `stopped_by_person`. The harness sets it from recorded facts where it can (the cancelled question, a budget stop or overflow, a reader that failed twice, a filed generator or blocking request, an engine error), else `Complete` asks the author for `reason`. The page shows each with whose word it is and counts them; the reason never changes what passes.

## Queueing on the running service

`strata-agent submit <kind> <brief.json>` posts to `POST /api/authoring`, which prepares the brief and queues the run; the worker drives it,
each in a slot of its own, with the same gate, saved candidates and draft submission as `author`. Every registered kind is taken. The Flashtap
server is the service's `FLASHTAP_URL`, needed only by the kinds that submit a draft there (`round_template`, `story`, `lesson`); `--no-draft`
submits nothing.

A brief names no path on the caller's machine. A field that is a file (`Kind.file_fields`; today the redraw's `image`) is an uploaded artifact:
send the bytes to `POST /api/artifacts` (a PNG, JPEG, WEBP or GIF up to 25 MB, its type read from the bytes) and put `artifact://<sha256>` in the
field. `submit` does this for a brief that names a file, and the service refuses a path. `author` takes the brief the same way (the same upload
and intake, `authoring/submit.py`) and differs only in running it in its own process, so a change in that folder can be tried. A brief's `_`
keys are the engine's own and are dropped on both. The upload route has no login of its own, like the rest of the API.
`--wait` polls until the run ends. A worker restart leaves a run to be taken up from its checkpoint once its lease lapses.

## Slots

The worker has `worker_parallel` slots. A queued run (`worker --run ID`) and a queued pull request review (`worker_review_command`) each
take one, as a process of their own, reviews first. A slot is a lock on a file in `~/.strata-agent/slots`, held by the job, so restarting
the worker does not lose count of jobs that carry on (the unit needs `KillMode=process` for them to).

Free slots go to reviews first, then queued runs by priority (`submit --priority high|normal|low`), oldest first within one. Submit bulk loads as `low`.

## When a reader cannot run, and what readers are told

- A reader that fails for a reason that is not the artifact's (the model or review run did not answer) twice in a row lets the run end `blocked`, without the usual minimum number of versions. A success resets the count.
- Each reading of `round_template` and `round_spec` is told what earlier readings of the run asked for, so it does not ask for the opposite.
- A passing reading answers `passed` alone; what the reader still doubts is in `advisories`. `check` shows the verifier's error and warning counts for a round template.
