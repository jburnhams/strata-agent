# Redrawing a colour still as a clean SVG

Status: **proposal** (the owner has not adopted it). Written 2026-12-07 after reading the vectorise harness (`src/strataagent/vectorise/`), `builtins.py` and `gates.py`.

## The task

Redraw one video still of a hand-made title card (patterned wallpaper, a sheet of blank paper, hand-lettered text, four small card pictures) as a clean SVG: the still as it might have looked before it was filmed, not a copy of the tape. The reference is soft, grainy and colour-shifted, so a faithful trace is the wrong goal. The policy is the existing `clean` one (`vectorise/scene.py`, `PolicyName`).

The result is judged **qualitatively**: a second model decides whether the redraw reads as the same frame and is a better picture than the last step. Numbers are rough hints and guards, never the decision.

First version scope (owner, 2026-12-07): SVG only, no image generation. The four pictures are flat colour blocks that match layout, palette and rough shape. The wallpaper, the paper and the lettering are what must match closely.

## What exists and what it does not cover

The harness was built for ink-on-paper engravings and its metrics assume that.

| Exists | Fit for this task |
|---|---|
| Scene graph with `fill`, `stroke`, `z_order` and kinds `line`, `circle`, `rect`, `ellipse`, `polyline`, `bezier`, `hatch`, `fallback_svg` | Colour is representable. Flat shapes and paper are `rect` and `polyline`. |
| `inspect_scene` regions, `top_improvable_regions`, `apply_candidate`, `rollback`, `submit_svg` | Regions are ink connected components with ink IoU gaps. Colour regions do not exist. |
| `InspectImage` with `region` zoom and `pin` | Shows the reference or a render, one image at a time. No side-by-side. |
| Stroke fitters and skeleton splitting (`fitters.py`) | Right for the lettering (dark ink on pale paper), once the text region is cut out. |
| `resvg` rendering (`render.py`), `compute_metrics`, `render_diff_png` | Greyscale ink metrics only. |
| `SpawnSubagent` and the shared budget ledger | One sub-agent per region fits, and the tree shares one budget. |
| `gates.py` | A human approval edge after a candidate exists. It is not a model judge inside the loop. |

Not present: colour sampling, colour regions, a repeated-pattern component, a side-by-side compare, edits of a single shape by id, and a second-model judge.

## The loop

1. **Prepare the reference** (deterministic, before the agent): crop to the frame, light denoise, and a k-colour blob map with labelled regions. The agent sees both the cleaned reference and the blob map.
2. **Plan**: name the regions (background, paper, lettering, each picture) and say what "matches" means for each.
3. **Block in** the large flat shapes first, then the pattern, the lettering and the pictures.
4. **Compare**: render, then show reference | render side by side, plus a zoom on the region being worked.
5. **Judge** (second model, different from the drawer): given the reference, the previous render and the new render, say which is closer and better, name the region most in need of work, and give the reason in words.
6. **Keep or revert** on the verdict (`rollback` exists). A guard reverts a step the judge liked if a rough check collapses (for example the sheet's area or the ink coverage of the lettering).
7. **Stop** on a judge verdict of "same frame, nothing large left" (a completion gate) or on the step budget, and report what still differs.

Sub-agents: one per region once the blocking-in is done, under the run's shared budget.

## Tools to build, in order

Each is a harness tool in `vectorise/agent_harness.py` with a unit test on a synthetic colour fixture (a real render, not a mock).

1. **`compare`**: a side-by-side PNG (reference | render | diff) of the whole frame or a crop, in `render.py` terms. Needed before any judge.
2. **`sample_colour` and `color_regions`**: dominant colours of a crop, and the blob map as regions with ids, area, bbox and mean colour. Gives `inspect_scene` colour regions beside ink regions.
3. **Shape edits by id**: `add_shape`, `set_fill`, `move_shape`, `remove_shape` on `rect`, `ellipse`, `polyline`, `bezier`, so one step is one small change and can be reverted alone.
4. **Pattern component**: a `tile` kind (one motif, an origin, two pitch vectors, a clip region) rendered with `<use>`, and `fit_lattice` that estimates pitch and phase from the reference by autocorrelation. The wallpaper is one motif placed on a lattice, not hundreds of traced dots.
5. **Text region**: cut the lettering out of the paper by colour, then run it through the existing skeleton and stroke fitters. Strokes stay strokes, which keeps the hand-lettered look.
6. **`judge`**: calls a second model through strata-models with the three images and a short rubric, returns `{verdict, worst_region, reason}`, and logs the reason on the run. It needs the same size limits as other tool results (reasons stay short).

## The judge

- A different model from the drawer, because a model prefers its own work. Default to the cheaper model with the same role; a paid or larger model needs a stated reason.
- **Pairwise** (previous vs new), not a score out of ten.
- **Calibrate before use**: run it on pairs where the better one is known (a good render against a deliberately damaged one, and a pair differing only slightly), through the eval path that `vectorise/eval_export.py` already feeds. If it cannot pick reliably, the loop cannot be trusted.
- Every keep and revert is stored with the reason, so a person can read why the agent made each call.

## Data stays out of the repo

The still is a private family recording. It is imported into the app's own store (the `vectorise import` path), never committed, and fixtures in tests are synthetic colour pictures with a similar structure (a patterned ground, a sheet, a few small framed panels, lettering).

## Open decisions for the owner

- Which model judges, and whether it needs an image input role added to strata-models.
- Whether the pattern and text tools should live in strata-agent or, as the research supplement argues for specialist models, behind MCP in strata-models.
- A decision row in agent-design for the in-loop second-model judge, if it is adopted (a change to what Keel does).
