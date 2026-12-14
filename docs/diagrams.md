# Drawing a diagram from a written brief

Status: **built** (`src/strataagent/diagrams/`, 2026-12-14). Redraw (`docs/still-redraw.md`) starts from a picture and a vectorisation starts from ink; this task starts from **words**, and is the one a lesson's diagram, a story's scene picture, a `Hotspots` map or a `GridWorld` board is drawn with. What it shares with redraw is the drawing model (`strata_python.svg`: `Drawing`, `Shape`, the SVG guard and the renderer) and the Keel judge pattern (agent-design `spec/keel/tools-and-agents.md` §4h); it drops every tool that needs a reference picture (colour blobs, `trace_parts`, `fit_lattice`, `find_motifs`, outline overlay).

Run it with `strata-agent diagram BRIEF.json [--out file.svg] [--png file.png] [--font FILE.ttf]`; a parked or restarted run is rebuilt by the worker (workload `diagram`).

## The brief

`DiagramBrief` (`diagrams/brief.py`, JSON):

| field | meaning |
|---|---|
| `title`, `width`, `height`, `background`, `font_family` | the picture; `font_family` is a bundled family (default `Instrument Sans`; or `Geist`) or the family name inside a font file the run is given |
| `palette` | colour roles (`{role: #hex}`): a shape's fill and stroke (and a scatter's points) must be one of these or the background. Empty: any colour |
| `elements` | `{id, what}`: the things in it. The id is the **shape id** that draws it; extra shapes of one element are named `<id>__<part>` (`hen__wing`), and the position checks measure them as one box |
| `labels` | the words it prints, each a `text` shape. No other word may be drawn, and every label must be |
| `relations` | `{a, relation, b, tolerance?}` between two elements: `left_of right_of above below inside overlaps apart same_row same_column`, measured on the **rendered** boxes with a give in pixels (default 4) |
| `requirements` | sentences a person checks by looking. Each is one frozen acceptance criterion: the author accounts for it as `met` at completion (the gate compares the exact text) and the judge gets it as its rubric |

## How a run goes

1. The author gets the brief as text and the tools `add_shape`, `edit_shape`, `remove_shape`, `list_shapes`, `rollback`, `render` (whole picture or a zoomed region), `check`, `judge`, plus the Keel built-ins and `Complete`. Every change shows the new render in the same answer.
2. **A change that breaks the brief never exists**: a colour outside the palette or a word that is not a listed label refuses the whole call ("Nothing was added"), with the sentence that says what to change.
3. `check` is free and measures the drawing against the brief in code (`diagrams/checks.py`): each element and label present, each position with the boxes it measured, the palette, and **text that renders as nothing** (a label with no font given to the renderer). It names exactly what is wrong.
4. `judge` shows a second model the previous approved render and the new one (PNGs the harness renders, never SVG; no author argument), in both orders (`unverified` on disagreement, a different model from the author, never ends the run, counted in the run's budget). It has no reference picture: the requirements, the elements by `[id]` and the positions are its rubric, and its report names the requirement and the **shape id** most at fault (`worst_element`). Only `better` keeps a step; anything else puts the approved drawing back.
5. **Code guards the judge**: a step the judge would like that breaks a position that held in the approved drawing is reverted without asking the judge at all (`verdict: reverted`, which names the sentence). A prettier picture cannot move something out of the place the brief gave it.
6. `Complete(done)` needs every requirement as `met`, a judge verdict that the approved drawing is good enough to stop, **and every code check passing on the approved drawing**. A run that stops on its budget records the last approved drawing, and `DiagramResult.problems` says what code still finds wrong with it, so a caller does not take a budget stop for a pass.

## Fonts

The renderer never uses system fonts, so a label draws nothing without a font file. To match the apps, the faces they use are **bundled** (`diagrams/fonts/`, SIL OFL, licence beside each file, `diagrams/fonts.py`): **Instrument Sans**, flashtap's `--font-sans` and the default `font_family`, and **Geist**, strata-react's own default. The apps load them from `@fontsource-variable` packages as woff2, which resvg cannot read, so these are the TrueType files of the same families from the Google Fonts release. They are variable fonts and resvg draws the default instance (regular weight), which is what a label wants.

A run resolves its font files as: `--font` files, else the `diagram_font` setting, else the bundled file for the brief's `font_family`. A brief with labels and no font file for its family is **refused before any model call**, and so is a font file that does not provide `font_family` (a probe string is rendered and must draw ink). The files are stored in the run's context, so a rebuilt run renders the same pixels. The test font for a family nobody bundles is `tests/data/fonts/Silkscreen-Regular.ttf`.

## Settings

**Free groups only** (Jonathan, 2026-12-14): the author, the judge and the after-run analysis are refused unless their id is a free group (`free`, `free-small`..., or `free:<model key>`, which prefers that model and falls back to the rest of the group); `--allow-paid` / `allow_paid` spends money on purpose. `diagram_model` (default `free:nemotron-3.5-super-vl-free-opencode`) and `diagram_judge_model` (default `free:openrouter-gemma-4-31b-api`) are free models that take pictures, since both look at renders, and must differ; `diagram_retrospective_model` (default `free:muse-ember-1.1-api`); `diagram_font` (a font file used instead of the bundled one). Whether those models draw well is what the diagram evals are for: nothing here has run on a real model yet.

## Not built (next)

- **The direct-SVG-patch arm** (agent-design: the author is given the SVG source and returns a patch, checked and kept as one reversible step) next to the shape tools. The checks above already work on any `Drawing`; a patch arm needs the patch format, a parser from SVG back to shapes (or a second history type) and the rule that a patch cannot drop a brief element id.
- **Evals** (the `diagram` role and its spec in strata-models: share of briefs with every requirement met on the final render, guards on cost and steps) and the judge's agreement with Jonathan's looks at the first diagrams. Nothing here is measured yet: the tests use a scripted model.
- Fitters that feed lettering and curves (the redraw lettering has the same gap); `Hotspots` and board briefs (a brief kind that also emits the hit regions from the element boxes).
