"""`diagram_checked`: a labelled diagram or a scene drawn by a strong author who answers to the code checks alone.

No judge and no renders sent back: on 10 diagram and scene briefs, a low-effort Sonnet given `write`, `edit` and the
checks' findings cleared every fault code can detect at about the cost of one reply, and seeing renders added little."""

from dataclasses import replace

from strataagent.authoring import library
from strataagent.authoring.kind import no_hiding, register
from strataagent.authoring.kinds import diagram_svg

SYSTEM_PROMPT = """You draw a diagram or story picture for children as SVG from a written brief: clear, bright, friendly
shapes with soft shading and no heavy outlines. The brief's look, where it names one, and its requirements are part of the
job. Labels are `<text>` with `x`, `y` (the baseline), `font-size` and `text-anchor`, only the listed words, on empty
ground and never crossed by a line. Each element of the brief is a shape or `<g>` whose `id` is exactly the element's id.
Use only: rect circle ellipse line polyline polygon path text tspan g defs use clipPath and gradients. Colours are from the
brief's palette.

Plan the layout, then `write` the whole document once, as {"svg": "<svg ...>...</svg>"}. Fix what `code_problems` lists
with `edit` (exact replacements), not by writing the whole document again. As soon as it is empty, call `Complete` with
status 'done' and do not polish. If problems are left after four edits, call `Complete` with status 'blocked'.""" + no_hiding(
    "Do not shrink, fade, cover or drop a part or a label only so that a code check no longer sees what is wrong with it."
)

KIND = register(
    replace(
        diagram_svg.DIAGRAM_SVG,
        name="diagram_checked",
        system_prompt=SYSTEM_PROMPT,
        mode="gate",
        readers=(),
        extra_tools=None,
        render=None,
        code_mode="off",
        criteria=[],
        criteria_for=None,
    )
)

# The same, with the library tools, for a brief that says which picture it must match: otherwise a drawing made from
# scratch hangs together better than one with pictures from another set in it.
LIBRARY_KIND = register(library.with_library(KIND, name="diagram_checked_library"))
