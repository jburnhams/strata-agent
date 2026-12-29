"""Flashtap is tap only (the owner, 2026-12-29): what every agent that writes or reviews a round of it is told.

Flashtap states the same rule in its AGENTS.md and refuses the known breaks itself (`NOT_TAP_ONLY`).
"""

TAP_ONLY = """Flashtap is tap only. A round asks a learner to show or learn knowledge and intelligence by tapping, picking and simple
placing. It never needs exact timing (tapping to a beat), drawing, tracing or colouring by hand, a ruler or cutting tool, precise
dragging or other dexterity, or speaking. Typing is fine while nothing times it. A countdown to remember or count is fine."""

WRITER = (
    f"{TAP_ONLY} Never write a round that needs one of the ruled-out things (untimed typing is not one): if the brief asks for it, call `Complete` with status "
    "'blocked' and say so."
)
