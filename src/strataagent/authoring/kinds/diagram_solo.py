"""`diagram_solo`: one emoji drawing in one reply, checked by code and by no model.

A strong author writes the whole SVG once. There is no judge, no looking at renders and no editing: measured on 16 briefs,
one low-effort Sonnet reply drew as well as the judged loop at a fraction of its cost. The one thing left is what code can
see, so a drawing with a fault gets one more `write`."""

from dataclasses import replace

from strataagent.authoring import library
from strataagent.authoring.kind import no_hiding, register
from strataagent.authoring.kinds import diagram_svg
from strataagent.diagrams import looks

# The one look the prompt speaks for: only drawings in it are sent here.
LOOK = "child-vivid"
_LOOK = looks.resolve(LOOK)

SYSTEM_PROMPT = (
    "You draw one children's picture in emoji style as SVG from a written brief: one thing, or a calm scene. Style, "
    + _LOOK.summary
    + " "
    + " ".join(_LOOK.guidelines)
    + """ Draw what the brief lists and nothing more: the walls, floor, sky or ground of a scene when they are
among its elements, and otherwise none. Use the brief's canvas size, and fill every shape from its palette (`fill="none"` on a path that is only stroked).

Plan the shapes and proportions, then `write` the whole document once, as {"svg": "<svg ...>...</svg>"}. Each element of
the brief is a `<g>` whose `id` is exactly the element's id. Use only: rect circle ellipse line polyline polygon path g
defs use clipPath and gradients. If `code_problems` comes back empty, call `Complete` with status 'done' straight away. If
it lists problems, `write` once more with them fixed, then call `Complete`: 'done' if none are left, else 'blocked'. Do not
write a third time and do not polish."""
) + no_hiding(
    "Do not shrink, fade, cover or drop a part only so that a code check no longer sees what is wrong with it."
)

KIND = register(
    replace(
        diagram_svg.DIAGRAM_SVG,
        name="diagram_solo",
        system_prompt=SYSTEM_PROMPT,
        mode="gate",
        readers=(),
        extra_tools=None,
        edit_tool=False,
        render=None,
        # Every turn and every line of a final account is paid for again: no code tools, nothing to account for.
        code_mode="off",
        criteria=[],
        criteria_for=None,
    )
)

# The same, with the library tools, for a brief that says which picture it must match: otherwise a drawing made from
# scratch hangs together better than one with pictures from another set in it.
LIBRARY_KIND = register(library.with_library(KIND, name="diagram_solo_library"))
