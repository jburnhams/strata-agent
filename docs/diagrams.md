# Drawing a diagram from a written brief

Status: **built** (`src/strataagent/diagrams/`, 2026-12-14). Redraw (`docs/still-redraw.md`) starts from a picture and a vectorisation starts from ink; this task starts from **words**, and is the one a lesson's diagram, a story's scene picture, a `Hotspots` map or a `GridWorld` board is drawn with. What it shares with redraw is the drawing model (`strata_python.svg`: `Drawing`, `Shape`, the SVG guard and the renderer) and the Keel judge pattern (agent-design `spec/keel/tools-and-agents.md` §4h); it drops every tool that needs a reference picture (colour blobs, `trace_parts`, `fit_lattice`, `find_motifs`, outline overlay).

Run it with `strata-agent diagram BRIEF.json [--arm shapes|svg] [--out file.svg] [--png file.png] [--font FILE.ttf]`; a parked or restarted run is rebuilt by the worker (workload `diagram`).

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

## Two ways to draw (`--arm`)

Jonathan, 2026-12-14: models write SVG well now, so one direct call (or several, a part each) iterated until the judge is happy may beat tools that abstract over SVG. Both are built, with the same brief, code checks, judge, budget and free-group rule, so the comparison is fair and only what the author holds differs:

| | `shapes` (default, `harness.py`) | `svg` (`svg_harness.py`, `svgsource.py`) |
|---|---|---|
| the author's tools | `add_shape`, `edit_shape`, `remove_shape`, `list_shapes`, `rollback`, `render`, `check`, `judge` | `write_svg` (whole document), `set_part` (one element by id, or several as `parts`), `patch_svg` (exact replacements, each `old` once), `remove_part`, `get_svg`, `list_parts`, `rollback`, `render`, `check`, `judge` |
| what a step is | a validated shape change | a validated document: a change that is not well-formed, uses a tag outside the allow list (no `style`, `image`, filters), paints outside the palette, prints an unlisted word, sets another font, repeats an id, or **drops a brief element id** is refused before it exists (`remove_part` says it is meant) |
| history | snapshots of the `Drawing` | snapshots of the source text; undo is restoring one; replay is from the ledger |
| element boxes | render of the element's shapes alone | render of the document with every other drawn thing hidden (`display="none"`; defs and gradients stay) |

The saved SVG of the `svg` arm is the author's own document (normalised by the XML serialiser, with the brief's size, viewBox and font set on the root and a background `rect` first).

`strata-agent diagram-arms BRIEF.json... [--runs N] [--out rows.json]` runs every brief through both arms (alternating, so a slow or rate-limited service does not favour one) and prints, per arm, the share of runs that **met the brief** (the run ended `done` and code finds nothing wrong on the approved drawing) with mean cost, turns and judgements. Sample briefs are in `docs/diagram-briefs/` (a hen beside a barn, three plates of two apples, the parts of a plant). This is the seed of the strata-models `diagram` role evals: same primary metric, paired by brief, cost and turns as guards. Nothing has run on a real model yet, so no arm is known to win; the judge's agreement with a person's look at the first diagrams is a separate check (not made here).

## The svg arm as a coding agent (`claude/diagram-svg-agent`)

Jonathan, 2026-12-14: primitives tools do not help when the model can write SVG itself; treat the author as a coding agent whose code is SVG. So the `svg` arm has what a coding agent has:

- **Syntax feedback and auto-fix** (`diagrams/lint.py`). A parse error says `line L, column C: cause` with the line and a caret, not "not well-formed". Before parsing, `write_svg` auto-repairs what has one obvious repair: the markdown fence or prose around the answer, an XML declaration, a bare `&`, a missing `xmlns`. The answer lists `auto_fixed`, so the author knows the kept document is not the one it wrote.
- **Lint warnings** ride along on every change answer (`lint`, at most 8; the `lint` tool lists all and also the render-based ones): a path whose `d` will not draw (command letters and number counts, arc flags), a rect/circle/ellipse with no size, polygon points not in pairs, text without `x`/`y` or too small, a `use` or `fill="url(#..)"` to a missing id, an empty group, a shape with no fill and no stroke (painted black), a shape wholly off the picture. Warnings never refuse a change; the brief's rules still do that.
- **Render-based layout checks** in `check` (and so in `Complete`): text that touches or runs off the picture's edge and text overlapping text are **problems** (they block `Complete`); low contrast of a label against the background is a warning (it may sit on a shape).
- **Layout tools**: `measure` (measured boxes of any element ids, and the width and height any text will take in the brief's font, for placing labels before drawing them) and `render` with `grid: true` (a coordinate grid over the picture to read positions off).
- **Code mode** (`diagrams/script.py`, tools `run_python` and `get_python_docs`): a **persistent Python session** scoped to the run (the generic `sandbox.py`: Monty by default, a subprocess fallback, swappable; see below), so the author defines a helper once (`def post(x, y, i): ...`), inspects a value, and reuses it, instead of writing the same code again. The kit (`el g rect circle ellipse line polygon path text regular_polygon star rotated ring row grid lerp mix`) is already defined; `emit(...)` sends top-level parts, each with an id, to the drawing exactly as `set_part` does, so they pass the same gate (a script is not trusted more than typed text); what is only printed comes back as `output` and the last expression as `value`; `save_artifact(name, content, media_type)` returns a file, which is stored through the existing artifact store (kind `code_output`, produced by the run) and attached to the answer (images are shown to the model). A call that fails changes neither the session nor the drawing. `random` is seeded; replay re-runs the ledger's `run_python` calls in order and checks each output digest, and refuses to rebuild if one differs.
- **The sandbox** (`strataagent/sandbox.py`, generic: any task can offer `code_tools(CodeSession(prelude), docs=..., handle=...)`; diagrams are the first user): a `Runner` interface (setting `sandbox_runner`: `auto`, `monty` or `subprocess`). **Monty** (Pydantic's Python interpreter in Rust, `pydantic-monty`): no filesystem, environment, network or host imports inside it; 10 s, 256 MB and recursion limits; state persists natively. The **subprocess** runner (bubblewrap with a read-only `/usr`, no home, no network, the system Python, rlimits; else `unshare -rn`) re-runs the successful calls before each new one, and is the reference: tests check both runners give identical output. With no runner available the tools are not offered (code never runs unsandboxed).
- **Section sub-agents** (`diagrams/sections.py`, tool `draw_section`): for a big diagram the author gives up to 4 sections `{name, ids, region?, labels?, notes?}`. Each runs as a child run (visible in the run tree, charged to the same budget, a free-group model like its parent) with the same tools minus the judge, rollback and `remove_part`, on a section brief (its elements, the relations among them, only the labels it is given, and a requirement `Everything stays inside the region`, which `check` measures). A section ends when its own code checks pass (no judge: the judge looks at whole pictures). The parent applies each child's parts through the same gate as `set_part`, one change per section; a section that failed, drew outside its region or would overwrite a part that is not its own changes nothing, and the others stand. The ledger records the XML applied, and a replay applies that XML instead of running a child again.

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

**Free groups only** (Jonathan, 2026-12-14): the author, the judge and the after-run analysis are refused unless their id is a free group (`free`, `free-small`..., or `free:<model key>`, which prefers that model and falls back to the rest of the group); `--allow-paid` / `allow_paid` spends money on purpose. `diagram_model` (default `free:muse-ember-1.1-api`: Muse Ember 1.1 takes pictures and tools and is free with a high rate limit until 2026-12-15, so the author, which makes most of the calls and reads the most tokens, uses it; after that it leaves the free groups by itself and the next free model takes over) and `diagram_judge_model` (default `free:nemotron-3.5-super-vl-free-opencode`, a free model that takes pictures; it must differ from the author) ; `diagram_retrospective_model` (default `free:muse-ember-1.1-api`); `diagram_font` (a font file used instead of the bundled one). Whether those models draw well is what the diagram evals are for: nothing here has run on a real model yet.

## Not built (next)

- **Evals proper** (the `diagram` role and its spec in strata-models: share of briefs with every requirement met on the final render, a minimum effect worth a change, guards on cost and steps, prompt versions and model candidates). `diagram-arms` is the in-repo seed; it has not run on a real model.
- Calibrating the judge against a person's looks at the first diagrams.
- Fitters that feed lettering and curves (the redraw lettering has the same gap); `Hotspots` and board briefs (a brief kind that also emits the hit regions from the element boxes); a unified-diff patch form for the `svg` arm (exact replacements and per-part rewrites are built).
