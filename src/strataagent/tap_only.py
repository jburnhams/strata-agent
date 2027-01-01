"""Flashtap is tap only (the owner, 2026-12-29): what every agent that writes or reviews a round of it is told.

Flashtap states the same rule in its AGENTS.md and refuses the known breaks itself (`NOT_TAP_ONLY`).
"""

from strataagent import school_years

TAP_ONLY = """Flashtap is tap only. A round asks a learner to show or learn knowledge and intelligence by tapping, picking and simple
placing. It never needs exact timing (tapping to a beat), drawing, tracing or colouring by hand, a ruler or cutting tool, precise
dragging or other dexterity, or speaking. Typing is fine while nothing times it, as long as the board
has keys on the screen: every round can be done with a mouse alone. A countdown to remember or count is fine."""

# What a writer does about a question that asks for the one that is not (the reviewer's two rules, `roundreview/harness.py`).
NEGATIVE = (
    "A negative question asks for the one that is NOT something, is different or is wrong (an odd one out, spot the mistake). It is "
    "welcome under two rules: a first step never asks one, so the learner meets 'which one is' first, and an odd one out has at least "
    "three things to choose from, since with two either is the odd one. Put the steps that ask one in the template's "
    "`extensions.negative`: `true` for every step, or their numbers counted from 0, such as [2, 3]."
)

# How a kind grows (the owner, 2027-01-01, after rounds that opened with eight numbers to sort or empty boxes to type in).
LADDER = (
    "The first step is the smallest, easiest possible way to introduce the topic to a child: write that one first, and the harder "
    "steps from it. How a learner answers climbs too. The first step is multiple choice: one tap on one of a few things. A single entry (one number "
    "or word put in) comes after it, and several entries in one round only on later steps. Each step makes one thing harder: more "
    "things, larger numbers, or an aid taken away, never two at once. A first step asks for one decision, or very few, with single "
    "digits and things a learner tells apart without reading. Whatever must be read and is not the skill is said aloud or shown by a "
    "picture. Labels are the shortest word that says it ('Odd', not 'odd numbers'). A generator that can only take entries may start "
    "with one when another kind asks the same skill by multiple choice first: name it in `extensions.follows`."
)

WRITER = (
    f"{TAP_ONLY} Never write a round that needs one of the ruled-out things (untimed typing is not one): if the brief asks for it, call `Complete` with status "
    f"'blocked' and say so.\n\n{NEGATIVE}\n\n{LADDER}\n\n{school_years.WRITERS}"
)
