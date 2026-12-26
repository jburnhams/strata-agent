"""Compile Etch's bounded PictureSpec into the brief of an existing diagram authoring kind."""

import importlib
from typing import Any, cast

from strataagent.authoring.kind import KINDS, Kind
from strataagent.diagrams import looks
from strataagent.diagrams.brief import DiagramBrief, Element, JudgeSpec, Relation
from strataagent.etch.contract import DrawingDefinition

KINDS_ALLOWED = ("diagram_svg", "diagram_shapes")
_RELATIONS = ((" is left of ", "left_of"), (" is inside ", "inside"))


def _drawing_look(name: str) -> str:
    """The strata-agent look (`diagrams/looks.py`) Etch's look name stands for, else none: Etch's other looks (an imported
    icon set) are provenance, and a name strata-agent does not know changes nothing but the style sentence."""
    if not name:
        return ""
    try:
        return looks.resolve(name).name
    except ValueError:
        return ""


# Checks every Etch drawing has to pass, whatever its spec says, because the faults they catch are common in drawn
# pictures and a person spots them at once: things that float, outlines drawn through the middle of one object, and
# parts cut off by the edge, plus design quality and likeness. They are requirements, so the judge can cite them.
REALISM = (
    "Anything that stands on, spans or hangs from something else visibly touches it: a bridge meets the ground at both "
    "ends, a thing on a surface rests on it, nothing floats with a gap beneath it",
    "Parts that make up one object join with no gap and no seam or outline lines inside the object where they meet (a bone "
    "is one shape, not a shaft with four circles outlined on it)",
    "The whole subject is inside the picture: nothing is cut off by the edge, and it fills a sensible share of the canvas",
    "A stranger would name the subject at a glance and find it plausible: its proportions, parts and details are those of the "
    "real thing, with enough detail to tell it from similar things, and nothing about it looks wrong or odd; when it falls "
    "short, name the one change that would make it more readily recognisable or believable",
    "The picture is well designed, as a professional icon or illustration would be: the subject is large and centred with "
    "balanced margins, the shapes are confident and clean (no thin hairlines, ragged edges or stray marks), the colours are a "
    "small harmonious set with enough contrast, and the level of detail is even, neither bare nor fussy; when it is plain, "
    "awkward or amateurish, name the one change that would most improve it",
    "It is a good likeness and a representative example of its subject, the version most people picture first: not too "
    "simplistic (a bare geometric stand-in), not esoteric or unusual, not abstract; when it is, name what a typical picture "
    "of the subject would show that this one lacks",
)

# How a drawing says what can move in it. Etch reads these attributes (`etch.tags.declared`) and proposes them to a person;
# they change nothing that is drawn. It goes in the overview, not the requirements: the judge cannot see attributes.
PARTS = (
    "If the thing has parts that move on their own in real life (a wheel, a lid, a door, a hand, a wing, a flag), draw each "
    'as its own shape or <g> with an id and record it: data-moves="wheel|hinge|slider|chain|soft|still|attached"; '
    'data-pivot="x y" (where it turns, for wheel, hinge, chain and soft); data-limits="low high" in degrees for a hinge; '
    'data-travel="dx dy" for a slider; data-turn="clockwise|anticlockwise" for a wheel, the way it goes round on screen '
    'when the thing goes forwards (a vehicle facing left turns anticlockwise), left out if it goes either way; data-on="id" when it hangs from a marked part it is not nested in. "still" stays on '
    'the ground while the thing moves; "attached" goes with its parent. Coordinates are the picture\'s, so put no transform '
    "on or around a marked part. Mark nothing on a thing that only moves as a whole."
)


def compile_brief(definition: DrawingDefinition, *, authoring_kind: str, look: str = "") -> tuple[Kind, dict[str, Any]]:
    """The same labels, elements and judge as an ordinary diagram task; Etch's relations stay verbatim criteria."""
    if authoring_kind not in KINDS_ALLOWED:
        raise ValueError("Etch uses only diagram_svg or diagram_shapes.")
    importlib.import_module("strataagent.authoring.kinds")  # registers every kind
    picture = definition.picture
    elements = [Element.model_validate(item) for item in picture.elements]
    ids = {e.id for e in elements}
    relations: list[Relation] = []
    for text in picture.relations:
        for phrase, relation in _RELATIONS:
            if phrase in text:  # these forms also get a code check; any other stays a judge criterion
                left, right = (part.strip() for part in text.split(phrase, 1))
                if left in ids and right in ids:
                    relations.append(Relation(a=left, relation=cast(Any, relation), b=right))
    drawing_look = _drawing_look(look)
    # A named look supplies the ground unless Etch asked for another one. Whether Etch "set" it cannot be read from
    # model_fields_set (a stored request is validated again with every field set), so the default value means "not asked".
    ground: dict[str, Any] = (
        {}
        if drawing_look and definition.background == type(definition).model_fields["background"].default
        else {"background": definition.background}
    )
    brief = DiagramBrief(
        title=definition.key or picture.kind,
        width=cast(int, picture.canvas["width"]),
        height=cast(int, picture.canvas["height"]),
        look=drawing_look,
        palette=dict(definition.palette),
        **ground,
        elements=elements,
        relations=relations,
        labels=picture.labels,
        requirements=list(
            dict.fromkeys(  # the brief refuses a repeated requirement; a repeated line adds nothing
                [f"{e.id}: {e.what}" for e in elements]
                + [f"Relation: {value}" for value in picture.relations]
                + [f"Forbidden: {value}" for value in picture.forbidden]
                + list(REALISM)
                + list(looks.resolve(drawing_look).requirements if drawing_look else ())
            )
        ),
        overview=f"A {picture.kind}: {picture.alt}" + (f"\n\n{PARTS}" if authoring_kind == "diagram_svg" else ""),
        spec=JudgeSpec(
            intent=picture.alt,
            facts=[*picture.relations, *(f"Forbidden: {v}" for v in picture.forbidden)],
            style=("Clear, readable drawing" if drawing_look else "Flat, clear, readable drawing")
            + "; no unlisted words or forbidden content."
            + (
                f" Look: {look}{f' ({drawing_look})' if drawing_look and drawing_look != look else ''}." if look else ""
            ),
            composition="; ".join(picture.relations),
            common_failures=[f"Do not include: {v}" for v in picture.forbidden]
            or ["Do not invent content outside the PictureSpec."],
        ),
    )
    return KINDS[authoring_kind], brief.model_dump(mode="json", exclude_none=True)
