"""Compile the bounded Etch v1 PictureSpec into an existing diagram kind."""

from typing import Any, cast

from strata_python import web

from strataagent import __version__
from strataagent.authoring.kind import KINDS, Kind
from strataagent.diagrams.brief import DiagramBrief, Element, JudgeSpec, Relation

from .contract import DrawingDefinition

ADAPTER = "etch-picture-v1"


def compile_brief(definition: DrawingDefinition, *, authoring_kind: str = "diagram_svg", look: str = "") -> tuple[Kind, dict[str, Any]]:
    """A drawing has the same labels, elements, constraints and judge as the ordinary task."""
    if authoring_kind not in {"diagram_svg", "diagram_shapes"}:
        raise ValueError("Etch uses only diagram_svg or diagram_shapes.")
    picture = definition.picture
    elements = [Element.model_validate(item) for item in picture.elements]
    relations: list[Relation] = []
    for text in picture.relations:
        # Etch relations also remain verbatim judge criteria. These familiar forms get a code check too.
        for phrase, relation in ((" is left of ", "left_of"), (" is inside ", "inside")):
            if phrase in text:
                left, right = text.split(phrase, 1)
                relations.append(Relation(a=left.strip(), relation=cast(Any, relation), b=right.strip()))
    brief = DiagramBrief(
        title=definition.key or picture.kind,
        width=cast(int, picture.canvas["width"]),
        height=cast(int, picture.canvas["height"]),
        background=definition.background,
        palette=dict(definition.palette),
        elements=elements,
        relations=relations,
        labels=picture.labels,
        requirements=[f"{e.id}: {e.what}" for e in elements]
        + [f"Relation: {value}" for value in picture.relations]
        + [f"Forbidden: {value}" for value in picture.forbidden],
        overview=f"A {picture.kind}: {picture.alt}",
        spec=JudgeSpec(
            look=look,            intent=picture.alt,
            facts=[*picture.relations, *(f"Forbidden: {v}" for v in picture.forbidden)],
            style="Flat, clear, readable drawing; no unlisted words or forbidden content.",
            composition="; ".join(picture.relations),
            common_failures=[f"Do not include: {v}" for v in picture.forbidden]
            or ["Do not invent content outside the PictureSpec."],
        ),
    )
    return KINDS[authoring_kind], brief.model_dump(mode="json", exclude_none=True)


def source_revision() -> str:
    """An available source identity, without exposing a private machine checkout path."""
    return web.source_commit(__file__) or str(__version__)


def adapter_digest() -> str:
    import hashlib
    from pathlib import Path

    text = "".join(v.read_text() for v in sorted(Path(__file__).parent.glob("*.py")))
    return hashlib.sha256(text.encode()).hexdigest()
