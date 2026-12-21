# Redrawing a colour still as a clean SVG, and what it asks of the harness

Status: **now the Redraw kind of the authoring engine** (`strata-agent author redraw`, [docs/authoring.md](authoring.md); the stand-alone `strata-agent redraw` task and `redraw/harness.py` were removed 2026-12-20, the tools kept in `redraw/pixeltools.py`); the "What is built" section describes the first version and is history; the rest of this note is still the design it follows. Written 2026-12-07 after reading the vectorise harness (`src/strataagent/vectorise/`), `builtins.py`, `gates.py` and the Keel design in [agent-design](https://github.com/jburnhams/agent-design). The design half is [agent-design #26](https://github.com/jburnhams/agent-design/pull/26) (`spec/keel/tools-and-agents.md` §4h, second models that judge).

## The task, and why it is a new kind of task

Redraw one video still of a hand-made title card (patterned wallpaper, a sheet of blank paper, hand-lettered text, four small card pictures) as a clean SVG: the still as it might have looked before it was filmed, not a copy of the tape. The reference is soft, grainy and colour-shifted, so a faithful trace is the wrong goal. The policy is the existing `clean` one (`vectorise/scene.py`, `PolicyName`).

The vectorisation harness so far scores a trace against ink in a greyscale engraving, with numbers. This task has a different shape: **build up a result step by step, and have a second model decide whether each step made it better**, because "reads as the same frame, cleaner" has no computed check. The owner's rule (2026-12-07): the judgement is qualitative; numbers are rough hints and guards, never the decision.

First version scope: SVG only, no image generation. The four pictures are flat colour blocks that match layout, palette and rough shape. The wallpaper, the paper and the lettering must match closely.

## What the design already gives (agent-design)

Keel is generic and "knows nothing about coding, tickets or reviews" (`spec/keel/README.md`). A new kind of task is therefore a **template** (prompt, tool groups, sub-agents, completion contract), not new platform code. What the template needs, and where the design says it comes from:

| Need | Design | State here |
|---|---|---|
| A task type | A template with agents, a grant per agent, a `report_schema`, a completion contract (`run-spec.md`, `endings.md` §5) | `vectorise.review` pipeline and the harness exist; this task is a second template |
| The rubric | Frozen `acceptance_criteria`, accounted for one by one at completion (`formats.md` §3c) | Not in the vectorise run yet |
| Several tools, one set of rules | Tool sources, groups and grants; MCP is the primary protocol (`tools-and-agents.md` §4a, `decisions.md`) | `mcp_client.py` exists; the vectorise tools are in-process in `agent_harness.py` |
| A second model that judges | A sub-agent with fixed rules, §4h (this proposal's design half) | Sub-agents exist (`SpawnSubagent`); no judge, no calibration |
| Many sub-agents under one budget | Shared ledger (`progress.md`, 2026-12-04) | Built |
| Grader validation | `eval.md` measurement rule 3: at least 50 labelled items, kappa, two runs, both orders | `eval_export.py` feeds strata-models evals; no judge set |
| One vocabulary | `README.md` (Keel): new capabilities are named for the integration, not the use case | Tool names here must not say "still" |
| Completion | "Completion gate" is the glossary word; agent-design's decision row says "completion checks" (open conflict, see `AGENTS.md`) | Gate wording kept |

So the harness work is mostly **supporting judges as a first-class thing** and **making the tools a source, not a special case**, not task-specific code.

## What the harness does not cover for this task

The vectorise tools assume ink on paper: regions are ink connected components with IoU gaps, metrics are greyscale, and an image is shown one at a time. Missing: colour regions, side-by-side compare, edits of one shape by id, a repeated-pattern shape, and any in-loop second model. The scene graph carries `fill`, `stroke` and `z_order`, but the renderer (`scene.py`) draws a fill only for `rect`, `circle` and `ellipse` (and `hatch` and `fallback_svg` paths); `polyline` and `bezier` are always drawn unfilled. So flat blocks and paper are `rect` or `ellipse` today, and an irregular filled shape needs a new filled-path kind or a renderer change. The stroke fitters suit the lettering (dark ink on pale paper) once it is cut out of the paper.

## The loop

1. **Prepare the reference** (deterministic, before the agent): crop, light denoise, and a k-colour blob map with labelled regions.
2. **Plan**: name the regions (background, paper, lettering, each picture) and say what matches means for each; these are the frozen acceptance criteria.
3. **Block in** the large flat shapes, then the pattern, the lettering and the pictures.
4. **Compare**: render, then show reference | render side by side, plus a zoom on the region being worked.
5. **Judge**: a second model (a sub-agent, §4h) gets the reference, the previous render and the new render and answers which is closer and better, the worst part, and why, in words. It runs in both orders when its verdict decides a keep or revert; a disagreement is `unverified` and keeps the previous version.
6. **Keep or revert** on the verdict (`rollback` exists). The run tracks the **last judge-approved scene** itself. The existing `best_svg` is updated on ink IoU (or a lower segment count within 0.01 of the best IoU), never on a judge verdict, and `rollback` does not clear it, and `finalize_run` records it when a run stops on its budget, so a candidate the judge rejected could otherwise be recorded. A budget stop must record the judge-approved scene, not `best_svg`. A guard reverts a step the judge liked if a rough check collapses (the sheet's area, the lettering's ink coverage).
7. **Finish** through the completion contract: the author reports each criterion `met` or not, the judge's last verdict is attached as evidence, and the completion gate decides. The judge never ends the run.

One sub-agent per region once the blocking-in is done, under the run's shared budget.

## Tools

Per the research supplement's architectural note (`docs/compact-vectorisation-models.md`), strata-agent is the platform and domain tools sit behind MCP. These are **image and vector tools**, named for what they do, offered as one tool source to any template; the redraw is the first user.

1. `compare`: side-by-side PNG (reference | render | diff), whole frame or a crop.
2. `sample_colour`, `color_regions`: dominant colours of a crop, and the blob map as regions (id, area, bbox, mean colour).
3. Shape edits by id: `add_shape`, `set_fill`, `move_shape`, `remove_shape`, so one step is one small, separately revertible change. `set_fill` only works on kinds the renderer fills (see above), so this step includes a filled-path kind.
4. A pattern shape (`tile`: one motif, origin, two pitch vectors, clip) and `fit_lattice`, which estimates pitch and phase by autocorrelation.
5. A text path: cut the lettering out by colour and send it through the existing skeleton and stroke fitters.

Whether this source lives in strata-models (shared serving, evals) or as a small server beside strata-agent is open (below). The existing in-process vectorise tools keep working; the new ones should not be added there.

## What strata-agent needs as a harness (the platform work)

1. **A judge sub-agent template and its report schema** (`judgement`: verdict, worst part, reason, done), with the both-orders rule and the `unverified` outcome in the engine, not in a prompt.
2. **A calibration run** for a judge: labelled pairs (a good render against a deliberately damaged one, and a close pair), agreement and self-agreement recorded with the judge's model and version, built on the eval export that exists.
3. **Per-run limits for judge calls** counted in the tree ledger, and each verdict stored on the run with its reason so a person can read why a step was kept or reverted.
4. **Acceptance criteria in a run spec** and the completion gate comparing them one by one (`formats.md` §3c), which this task and others share.
5. **A model choice for the judge**: a different model from the drawer, the cheaper one with the same role by default; a larger or paid model needs a stated reason.

## Data stays out of the repo

The still is a private family recording. It is imported into the app's own store (the `vectorise import` path), never committed. Test fixtures are synthetic colour pictures with the same structure (a patterned ground, a sheet, a few small framed panels, lettering).

## Open decisions for the owner

- Which model judges, and whether strata-models needs an image input role for it.
- Where the image and vector tool source lives: strata-models, or a small server beside strata-agent.
- Whether the in-loop judge is enough, or the stop-time grader in agent-design's `future.md` should follow once false `done` claims show up in evals.


## What is built (first version, 2026-12-07)

`strataagent.redraw` is a self-contained task package, not a change to the ink-specific vectorise harness. Run it with `strata-agent redraw <image> [--brief ...] [--criteria ...] [--out file.svg]`; a parked or restarted run is rebuilt by the worker (`worker.default_tools_for_run`, workload `redraw`).

- `strata_python.svg` (was `drawing.py` here): the scene as named shapes (`rect`, `ellipse`, `polygon`, `path`, `tile`, `scatter`), validated before anything changes, rendered to SVG. `tile` repeats one motif on a lattice inside a clip; `scatter` draws a motif at listed places, each with its own size and colour. Both are capped at 2500 instances.
- `colour.py`, `lattice.py`, `motifs.py`, `compare.py`: flat colour blobs and samples of the reference (many per call), a white point that undoes a colour cast, the repeat of a pattern (`fit_lattice`, autocorrelation), every copy of a small repeated thing (`find_motifs`), and side-by-side images with an amplified difference plus rough numeric hints. The hints are shown to the author only (the judge gets the reference, the two renders and the rubric); no number decides anything.
- `parts.py`: `trace_parts`, the whole picture in one call. The author names each part and its sort (`plain`, `flat`, `ink`, `pattern`); the harness traces them into shapes in place and pins close-ups so nothing has to be zoomed in on again. Needs `potrace` on PATH.
- `overlay.py`: the reference's outlines laid over the drawing's, scored (`placed`, `found`), with the move that would sit each shape best; `check_positions` can apply the clear ones. Hints for the author, never the verdict.
- `judge.py`: the second model of agent-design §4h. Each `judge` call renders the working drawing and asks which of previous and candidate is closer to the reference, in both orders. Each order is one model call with no tools that answers in JSON, kept as a child run for its cost and words; an answer outside that shape is asked for once more, so an order can take two calls. A disagreement is `unverified` and keeps the previous drawing. A judge that cannot be asked is an error, not a verdict: nothing is reverted. The judge never ends the run.
- `harness.py`: the tools (`colours`, `sample_colour`, `trace_parts`, `set_white_point`, `trace_pattern`, `fit_lattice`, `add_shape`, `edit_shape`, `remove_shape`, `list_shapes`, `compare`, `check_positions`, `judge`, `rollback`, plus the Keel built-ins) and `Complete`, which needs a judge-approved drawing and a good-enough verdict. A change shows its result in the same answer. Only a `better` verdict approves; anything else reverts the working drawing to the last approved one. A budget stop records the last approved drawing. Judge calls count against the run's turn budget.
- After the run, `retrospective.py` (generic, also `strata-agent retrospective RUN_ID`) has a model read the record and file problem reports about the tools. The first real runs filed none from inside: `Retrospect` calls recording nothing the normal outcome, the redraw prompt did not mention it, and a run out of turns is told to call only its ending.
- Models: `redraw_model` (default `claude-haiku-5-5-api`), `redraw_judge_model` and `retrospective_model` (default `gemini-3.8-flash-api`) in settings.

## Shared authoring adapter (2026-12-20)

The redraw kind on `strataagent.authoring` now exposes the reference tools above as a selected `ToolBinding` group. `authoring/svg_tools.py` reuses them behind common revision/ledger code, rather than duplicating the tracing algorithms or an authoring lifecycle. `read_reference`, `reference_size`, `drawing_from` and `shapes_artifact` are the public conversion helpers. On a successful trace the resulting shape list becomes an ordinary candidate, and colour/tuning state is recovered by replaying the real handlers on restart.

`author redraw BRIEF.json` is an optimistic comparison path; this task's own high-level entry point is not retired. Its pairwise second model can receive a repeated-complaint re-ask, and `same` plus good-enough preserves completion of the approved drawing when an equivalent candidate is reverted. The shared task is available as `strata-agent author redraw BRIEF.json`. The former `strata-agent redraw <image>` command and its task-specific harness were removed with the earlier consolidation; after-run retrospectives remain available through `strata-agent retrospective RUN_ID`. Matched workload results, including turns and cost, decide retirement; code sharing alone is not an efficacy result.

Author and judge must be different model ids (`run_redraw` refuses equal ones). Not built yet: a calibration set for the judge (agent-design `eval.md` rule 3), shapes with an arbitrary filled path from stroke fitters (lettering is by `path` shapes the author writes). First real runs (2026-12-08): a drawing the judge passed, after fixing an answer limit that Gemini's thinking used up. The agent-design decision lists the same gaps.
