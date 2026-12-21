"""Etch v1's bounded drawing request, copied as data rather than imported from Etch."""

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StringConstraints, field_validator, model_validator
from strata_python.contracts import ApiModel

_EXACT_ID = __import__("re").compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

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
    authoring_kind: Literal["diagram_svg", "diagram_shapes"] = "diagram_svg"


class Models(ApiModel):
    author: Identifier
    judge: Identifier

    @field_validator("author", "judge")
    @classmethod
    def no_selectors(cls, model: str) -> str:
        if not _EXACT_ID.fullmatch(model) or model in {"free", "default", "auto"}:
            raise ValueError("Etch needs exact model IDs, never groups, fallbacks, URLs or defaults.")
        return model


class Budget(ApiModel):
    max_turns: int = Field(default=15, ge=1, le=60)
    max_tokens_in: int = Field(default=100_000, ge=1000, le=500_000)
    max_attempts: int = Field(default=1, ge=1, le=5)
    max_cost_usd: Literal[0] = 0
    require_free_cost: Literal[True] = True


class RetryDrawing(ApiModel):
    pass


class ConsumeDrawing(ApiModel):
    picture_id: Identifier
    candidate_id: int = Field(ge=1)
    svg_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class GateAssertion(ApiModel):
    reader: str
    passed: bool
    done: bool
    finding: str = Field(max_length=2000)


class Checks(ApiModel):
    passes: bool
    problems: list[str] = Field(max_length=200)
    measurements: str = Field(default="", max_length=6000)
    artifact_record_present: bool


class Candidate(ApiModel):
    id: int
    version: int
    svg_sha256: str
    svg_bytes: int
    svg: str | None = None
    checks: Checks
    gates: list[GateAssertion]
    state: Literal["candidate_unapproved"] = "candidate_unapproved"


class ModelProof(ApiModel):
    model: str
    runtime: str
    backend: str
    prices: dict[str, float]
    catalogue_sha256: str
    checked_at: str
    available: Literal[True] = True
    local_only: Literal[True] = True


class Provenance(ApiModel):
    source_git_revision: str
    authoring_kind: str
    authoring_revision: int
    code_digest: str
    picture_spec_sha256: str
    definition_sha256: str
    request_digest: str
    models: dict[str, ModelProof]
    run_ids: list[dict[str, object]]


class DrawingStatus(ApiModel):
    id: str
    target: str
    status: str
    schema_version: Literal[1] = 1
    created_at: str
    updated_at: str
    attempt: int = Field(ge=0)
    max_attempts: int
    failure_code: str | None = None
    failure_detail: str | None = None
    candidates: list[Candidate]
    consumed_by: str = ""
    consumed_at: str | None = None
    revoked_at: str | None = None
    definition_sha256: str
    picture_spec_sha256: str
    models: Models
    budget: Budget
    cost_usd: float = Field(ge=0)
    consumed: bool
    revoked: bool
    provenance: Provenance
    live_candidate: Literal[False] = False


SubmitDrawing.model_rebuild()
