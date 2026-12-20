"""The diagram brief: what a picture drawn from words has to show, in a form code can check and a judge can read.

A brief is written by whoever needs the picture (a lesson, a story scene, a map). It names the **elements** the
picture is made of (their ids are the drawing's shape ids, so a check and a judge can both say which one is wrong),
the **labels** it may print, the **palette** it may paint with, the **relations** in space between elements ("the
hen is left of the barn"), and the **requirements**: sentences a person would check by looking. Each requirement is
one frozen acceptance criterion (agent-design Keel `formats.md` §3c, rule 6 of §4h): the author must account for it
as `met` at completion and the judge is given it as its rubric. Elements, labels and relations are also checked by
code (`checks.py`), because a number can say where a box is though only a model can say whether a hen looks like one."""

import re
from typing import Any, Literal, cast

from pydantic import Field, model_validator
from strata_python.contracts import ApiModel

from strataagent.diagrams import looks
from strataagent.diagrams.fonts import DEFAULT_FAMILY

ID = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")
HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
MAX_SIDE = 4000

RelationKind = Literal[
    "left_of", "right_of", "above", "below", "inside", "overlaps", "apart", "same_row", "same_column"
]
_PHRASE: dict[str, str] = {
    "left_of": "is left of",
    "right_of": "is right of",
    "above": "is above",
    "below": "is below",
    "inside": "is inside",
    "overlaps": "overlaps",
    "apart": "does not touch",
    "same_row": "is level with (same row as)",
    "same_column": "is in line with (same column as)",
}


class Element(ApiModel):
    """One thing in the picture. Its `id` is the id of the shape that draws it."""

    id: str
    what: str = Field(description="What it is and how it should look, in words.")


class Relation(ApiModel):
    """Where two elements sit relative to each other, measured on the render (their drawn bounding boxes)."""

    a: str
    relation: RelationKind
    b: str
    # How many pixels of give a relation allows: left_of holds when a ends no more than this past where b starts.
    tolerance: float = 4.0


class Check(ApiModel):
    """One thing the judge looks for in the picture, with the failure that would break it."""

    id: str
    look_for: str = Field(description="What a person sees when it is right.")
    fail_if: str = Field(description="What a person sees when it is wrong.")
    weight: int = Field(default=2, ge=1, le=3, description="3 matters most: a picture failing it is not acceptable.")
    element: str = Field(default="", description="The element id it is about, when it is about one.")


class JudgeSpec(ApiModel):
    """What only the judge reads: the detailed specification of a good picture, the way a lesson or story is specified.

    The author never sees it (it would be the answer key); the judge gets it appended to the brief's own rubric, and an
    eval can score a picture against `checks` one by one."""

    intent: str = Field(description="What the picture is for, who looks at it, and what they should take from it.")
    facts: list[str] = Field(default_factory=lambda: [], description="Ground truth the picture must not contradict.")
    checks: list[Check] = Field(default_factory=lambda: [])
    composition: str = Field(default="", description="Reading order, focus, spacing, balance.")
    style: str = Field(default="", description="How it should look: line, colour, friendliness, detail level.")
    common_failures: list[str] = Field(
        default_factory=lambda: [], description="Mistakes pictures like this usually make."
    )
    good: str = Field(default="", description="What an excellent picture of this looks like.")
    poor: str = Field(default="", description="What a picture that fails looks like.")

    def lines(self) -> list[str]:
        out = [f"Purpose: {self.intent}"]
        out += [f"Fact (must not be contradicted): {f}" for f in self.facts]
        out += [
            f"Check {c.id} (weight {c.weight}{', ' + c.element if c.element else ''}): right when {c.look_for}; wrong when {c.fail_if}"
            for c in self.checks
        ]
        if self.composition:
            out.append(f"Composition: {self.composition}")
        if self.style:
            out.append(f"Style: {self.style}")
        out += [f"Common failure: {f}" for f in self.common_failures]
        if self.good:
            out.append(f"An excellent picture: {self.good}")
        if self.poor:
            out.append(f"A failing picture: {self.poor}")
        return out


class DiagramBrief(ApiModel):
    """What to draw."""

    title: str
    width: int = 800
    height: int = 600
    background: str = "#ffffff"
    # The family the labels are set in: a bundled one (`fonts.BUNDLED`, default flashtap's Instrument Sans), or the family
    # inside a font file the run is given.
    font_family: str = DEFAULT_FAMILY
    # Colour roles the picture may use: a shape's fill and stroke must be one of these values (or none).
    palette: dict[str, str] = Field(default_factory=lambda: {})
    # A named look (`looks.LOOKS`): supplies the background and palette roles the brief does not set itself, and the style
    # guidelines the author follows and the scorer marks. Written leniently ("kids", "Child Vivid"); stored as its name.
    look: str = ""
    elements: list[Element] = Field(default_factory=lambda: [])
    # The words the picture prints, each as a `text` shape. No other word may be drawn; every label must be.
    labels: list[str] = Field(default_factory=lambda: [])
    relations: list[Relation] = Field(default_factory=lambda: [])
    requirements: list[str]
    # Where things go in broad terms, written with the specification (`overview.py`): the arrangement of the whole picture in a few plain
    # sentences, so the author starts with a plan instead of placing every element at once. Empty: the brief has none.
    overview: str = ""
    # The detailed specification only the judge reads (never shown to the author): see `JudgeSpec`.
    spec: JudgeSpec | None = None
    # Set only on the brief of a section sub-agent: (x, y, width, height), the part of the picture its elements stay in.
    region: tuple[int, int, int, int] | None = None

    @model_validator(mode="before")
    @classmethod
    def _apply_look(cls, data: object) -> object:
        """A named look fills in what the brief leaves open: its colours join the palette (the brief's own entries win)
        and its ground is the background unless the brief sets one."""
        if not isinstance(data, dict):
            return data
        given = cast(dict[str, Any], data)
        if not given.get("look"):
            return given
        raw: dict[str, Any] = {**given}
        look = looks.resolve(str(raw["look"]))
        raw["look"] = look.name
        raw["palette"] = {**look.palette, **cast(dict[str, str], raw.get("palette") or {})}
        raw.setdefault("background", look.ground)
        return raw

    @model_validator(mode="after")
    def _consistent(self) -> "DiagramBrief":
        if not 16 <= self.width <= MAX_SIDE or not 16 <= self.height <= MAX_SIDE:
            raise ValueError(f"width and height are from 16 to {MAX_SIDE} pixels.")
        if not HEX.match(self.background):
            raise ValueError("background is a hex colour like #ffffff.")
        for role, value in self.palette.items():
            if not HEX.match(value):
                raise ValueError(f"palette role {role!r} is {value!r}: use a hex colour like #c8b89a.")
        ids = [e.id for e in self.elements]
        for i in ids:
            if not ID.match(i):
                raise ValueError(
                    f"element id {i!r} must start with a letter and use only letters, digits, '_' and '-' (max 32)."
                )
        if len(set(ids)) != len(ids):
            raise ValueError("Element ids must differ.")
        for r in self.relations:
            for end in (r.a, r.b):
                if end not in ids:
                    raise ValueError(f"relation {r.a} {r.relation} {r.b}: {end!r} is not an element of the brief.")
            if r.a == r.b:
                raise ValueError(f"relation {r.a} {r.relation} {r.b} names one element twice.")
        if self.spec is not None:
            for c in self.spec.checks:
                if c.element and c.element not in ids:
                    raise ValueError(f"spec check {c.id!r} names {c.element!r}, which is not an element of the brief.")
        reqs = [q.strip() for q in self.requirements]
        if not reqs or any(not q for q in reqs):
            raise ValueError("A brief needs at least one requirement, and none may be empty.")
        if len(set(reqs)) != len(reqs):
            raise ValueError("Requirements must differ: each is accounted for by its exact text.")
        self.requirements = reqs
        return self

    def section(
        self,
        ids: list[str],
        *,
        region: tuple[int, int, int, int] | None = None,
        labels: list[str] | None = None,
        notes: str = "",
    ) -> "DiagramBrief":
        """The brief of one section of this picture: only the elements `ids`, the relations among them, the labels given
        plus the brief's labels its own elements name (`element_labels`: "box 1 H" carries `1` and `H`), and a requirement per
        element. A section whose elements name text and is given no labels would otherwise be told to draw no text at all.
        Coordinates stay the picture's own."""
        have = {e.id: e for e in self.elements}
        unknown = [i for i in ids if i not in have]
        if unknown or not ids:
            raise ValueError(f"A section names brief elements; not elements: {', '.join(unknown) or '(none given)'}.")
        extra = [w for w in labels or [] if w not in self.labels]
        if extra:
            raise ValueError(f"A section's labels come from the brief's labels; not in it: {'; '.join(extra)}.")
        reqs = [f"{i}: {have[i].what}" for i in ids]
        if region is not None:
            x, y, w, h = region
            reqs.append(f"Everything of this section stays inside x {x}-{x + w}, y {y}-{y + h}.")
        if notes.strip():
            reqs.append(f"Note: {notes.strip()}")
        return self.model_copy(
            update={
                "elements": [have[i] for i in ids],
                "relations": [r for r in self.relations if r.a in ids and r.b in ids],
                "labels": [w for w in self.labels if w in set(labels or []) | set(self.element_labels(ids))],
                "requirements": reqs,
                "spec": None,
                "region": region,
            }
        )

    def element_labels(self, ids: list[str]) -> list[str]:
        """The brief's labels that the descriptions of elements `ids` name, as whole words or phrases ("box 1 H" names `1` and
        `H`, not the `1` of `10`). A label of up to two characters must match in case, so a symbol is not found in a word."""
        text = " ".join(e.what for e in self.elements if e.id in ids)
        out: list[str] = []
        for w in self.labels:
            flags = 0 if len(w) <= 2 else re.IGNORECASE
            if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text, flags):
                out.append(w)
        return out

    def with_look(self, name: str, *, replace_palette: bool = True) -> "DiagramBrief":
        """This brief drawn in the look `name`: the look's background and (by default instead of the brief's own colours,
        so the whole picture follows the look) its palette. Raises ValueError for an unknown look."""
        look = looks.resolve(name)
        palette = look.palette if replace_palette else {**look.palette, **self.palette}
        return self.model_copy(update={"look": look.name, "background": look.ground, "palette": dict(palette)})

    def palette_text(self) -> str:
        """The palette as a refusal quotes it: roles and colours, or only the roles when there are many."""
        if len(self.palette) > 12:
            return "roles " + ", ".join(self.palette)
        return ", ".join(f"{k} {v}" for k, v in self.palette.items())

    def nearest_hint(self, colour: str) -> str:
        """' Nearest palette colour: role #hex.' for a colour outside the palette (empty when there is no palette)."""
        if not self.palette or not HEX.match(colour):
            return ""
        role, value = looks.nearest(colour, self.palette)
        return f" Nearest palette colour: {role} {value}."

    def palette_values(self) -> set[str]:
        return {norm_colour(v) for v in self.palette.values()} | {norm_colour(self.background)}

    def sentence(self, r: Relation) -> str:
        return f"{r.a} {_PHRASE[r.relation]} {r.b}"

    def criteria(self) -> list[str]:
        """The frozen acceptance criteria: the requirements, verbatim. Code accounts for the rest (see `checks`)."""
        return list(self.requirements)

    def rubric(self) -> list[str]:
        """What the judge is given: every requirement, then the elements and relations it should look for by id."""
        out = list(self.requirements)
        out += [f"[{e.id}] {e.what}" for e in self.elements]
        out += [self.sentence(r) for r in self.relations]
        if self.labels:
            out.append("The picture prints exactly these labels and no other words: " + "; ".join(self.labels))
        if self.look:
            out.append("Look to match: " + looks.resolve(self.look).score_item())
        if self.spec is not None:
            out += self.spec.lines()
        return out

    def context(self) -> str:
        return f"The picture is: {self.title}. Shapes are named by id; name the id of the worst one."

    def to_text(self) -> str:
        """The brief as the author reads it."""
        lines = [f"Title: {self.title}", f"Size: {self.width}x{self.height} px, background {self.background}"]
        if self.look:
            lines += looks.resolve(self.look).lines()
        if self.palette:
            lines.append("Colours you may use: " + ", ".join(f"{k} {v}" for k, v in self.palette.items()))
        if self.elements:
            lines.append("Elements (draw each as a shape, or a few shapes, whose id is exactly this id):")
            lines += [f"- {e.id}: {e.what}" for e in self.elements]
        if self.relations:
            lines.append("Where things sit:")
            lines += [f"- {self.sentence(r)}" for r in self.relations]
        if self.overview.strip():
            lines.append(
                "Layout overview (the plan for where things go, in broad terms; refine it as the drawing needs):"
            )
            lines.append(self.overview.strip())
        if self.labels:
            lines.append(
                "Labels to print, each as a `text` shape (these words and no others): " + "; ".join(self.labels)
            )
        return "\n".join(lines)


def norm_colour(colour: str) -> str:
    """A hex colour in one spelling, so #ABC and #aabbcc compare equal."""
    c = colour.lower()
    return "#" + "".join(ch * 2 for ch in c[1:]) if len(c) == 4 else c
