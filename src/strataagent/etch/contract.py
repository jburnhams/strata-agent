"""Etch v1's bounded drawing request, copied as data rather than imported from Etch."""

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StringConstraints, field_validator, model_validator
from strata_python.contracts import ApiModel

from strataagent.authoring.verdicts import VerdictBody

_EXACT_ID = __import__("re").compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
# strata-models' free groups: `free`, `free-small`, or `free:<model>` (the free group, that model first). A group never
# costs anything, which is what the allow-list in etch-service.json is for; `default` and `auto` stay refused.
_FREE_GROUP = __import__("re").compile(r"free(-[A-Za-z0-9]+)?(:[A-Za-z0-9][A-Za-z0-9._-]*)?")

Identifier = Annotated[str, StringConstraints(min_length=1, max_length=200)]
Colour = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]


class PictureSpec(ApiModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["illustration", "diagram", "map"]
    elements: list[dict[str, object]] = Field(max_length=40)
    relations: list[str] = Field(max_length=80)
    labels: list[str] = Field(max_length=40)
    forbidden: list[str] = Field(max_length=40)
    canvas: dict[str, object]
    alt: str = Field(min_length=1, max_length=3000)

    @field_validator("relations", "forbidden", "labels")
    @classmethod
    def nonempty_bounded_strings(cls, values: list[str]) -> list[str]:
        if any(not v.strip() or len(v) > 600 for v in values):
            raise ValueError("Each text item is nonempty and at most 600 characters.")
        return values

    @model_validator(mode="after")
    def check_v1_picture(self) -> "PictureSpec":
        if not self.elements:
            raise ValueError("At least one bounded visual element is required.")
        ids: list[str] = []
        for item in self.elements:
            if set(item) != {"id", "what"} or not isinstance(item["id"], str) or not isinstance(item["what"], str):
                raise ValueError("Each Etch element has exactly an id and what string.")
            if not item["id"].strip() or not item["what"].strip() or len(item["what"]) > 600:
                raise ValueError("Element IDs and descriptions are nonempty, descriptions at most 600 characters.")
            ids.append(item["id"])
        if len(set(ids)) != len(ids):
            raise ValueError("Element IDs must be unique.")
        if not self.relations:
            raise ValueError("At least one explicit spatial or semantic relation is required.")
        if any(type(v) is not int or not 64 <= v <= 2048 for v in self.canvas.values()) or set(self.canvas) != {
            "width",
            "height",
        }:
            raise ValueError("The bounded canvas has only integer width and height, each 64..2048.")
        return self


class Look(ApiModel):
    """Etch's current look metadata. It is provenance, not an invented drawing look."""

    id: str = Field(default="", max_length=200)
    revision: int = Field(default=1, ge=1)
    name: str = Field(default="", max_length=200)
    title: str = Field(default="", max_length=200)
    licence: str = Field(default="", max_length=500)
    attribution: str = Field(default="", max_length=2000)


class DrawingDefinition(ApiModel):
    version: int = Field(ge=1, le=10_000)
    key: Identifier = ""
    picture: PictureSpec
    background: Colour = "#ffffff"
    palette: dict[str, Colour] = Field(default_factory=dict, max_length=32)


class SubmitDrawing(ApiModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    external_id: Identifier | None = None
    target: Identifier
    idempotency_key: Identifier
    definition: DrawingDefinition
    models: "Models"
    budget: "Budget"
    look: Look | None = None
    # The picture this one is a later scene of: the author is shown it and draws what both have in common the same way.
    first_scene_svg: str = Field(default="", max_length=100_000)
    authoring_kind: Literal["diagram_svg", "diagram_shapes"] = "diagram_svg"


class Models(ApiModel):
    author: Identifier
    judge: Identifier

    @field_validator("author", "judge")
    @classmethod
    def no_selectors(cls, model: str) -> str:
        if model in {"default", "auto"} or not (_EXACT_ID.fullmatch(model) or _FREE_GROUP.fullmatch(model)):
            raise ValueError(
                "Etch needs an exact model ID or a free group (`free`, `free:<model>`), never a default, auto or URL."
            )
        return model


class Budget(ApiModel):
    max_turns: int = Field(default=15, ge=1, le=60)
    max_tokens_in: int = Field(default=100_000, ge=1000, le=500_000)
    max_attempts: int = Field(default=1, ge=1, le=5)
    # The most the run may cost, in dollars: 0 (the default) is a free-model run with a token-sized cap, and a run that costs
    # anything is then never consumed. A person who chooses a paid model sets a small ceiling (at most 1).
    max_cost_usd: float = Field(default=0, ge=0, le=1)


class RetryDrawing(ApiModel):
    pass


class ConsumeDrawing(ApiModel):
    picture_id: Identifier
    candidate_id: int = Field(ge=1)
    svg_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class DrawingVerdict(VerdictBody):
    """What a person made of the picture. The hash says which one they saw: a drawing cancelled as it finished can be drawn again under its id."""

    svg_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Candidate(ApiModel):
    """The one version that passed the gate. Never live: Etch stores it as an unapproved candidate."""

    version: int
    svg_sha256: str
    svg_bytes: int
    svg: str
    reviewed_by: list[str] = Field(default_factory=list)
    state: Literal["candidate_unapproved"] = "candidate_unapproved"


class DrawingStatus(ApiModel):
    id: str
    target: str
    status: Literal["running", "succeeded", "failed", "cancelled"]
    schema_version: Literal[1] = 1
    created_at: str
    updated_at: str
    attempt: int = Field(ge=1)
    max_attempts: int
    failure_code: str | None = None
    failure_detail: str | None = None
    candidate: Candidate | None = None
    authoring_run_id: int | None = None
    agent_run_id: int | None = None  # the run page: /runs/<agent_run_id>
    definition_sha256: str
    picture_spec_sha256: str
    models: Models
    budget: Budget
    cost_usd: float = Field(ge=0)
    consumed: bool = False
    consumed_by: str = ""
    live_candidate: Literal[False] = False


SubmitDrawing.model_rebuild()
