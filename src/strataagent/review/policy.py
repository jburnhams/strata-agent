"""Freeze a review profile and its complete behavior configuration.

The common PR-keyed choice hashes a canonical namespace and subject to an exact
64-bit draw. It consumes no random sequence and is independent of the existing
model/tool draw. Custom and explicit benchmark runtimes are labelled observations,
never randomized samples. Only the two existing profiles are assigned; no traffic
or budget is enabled.
"""

from __future__ import annotations

import dataclasses
import json
import types
from collections.abc import Mapping
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal, Self, Union, cast, get_args, get_origin, get_type_hints

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator
from sqlalchemy import select
from strata_python.contracts import ApiModel

from strataagent.choice_protocol import Choice
from strataagent.choice_protocol import select as choose
from strataagent.models import PrReview
from strataagent.review.choice import SEP, split

if TYPE_CHECKING:
    from strataagent.review.pipeline import ReviewRuntime

DRAW_NAMESPACE = "review-profile"
FROZEN_VERSION = 1
ProfileName = Literal["normal", "extended"]
Admission = Literal[
    "eligible_unsettled",
    "eligible_settled",
    "new_head",
    "fresh_followup",
    "manual_review",
    "legacy_admission",
    "not_eligible",
]
Source = Literal["normal", "explicit", "weighted", "legacy_runtime", "legacy_runtime_ambient"]


class ProfileAssignment(ApiModel):
    """The frozen choice, its integer policy and its draw, persisted in pipeline input."""

    model_config = ConfigDict(frozen=True)
    version: int = FROZEN_VERSION
    profile: ProfileName | None = None
    options: list[ProfileName] = Field(default_factory=list[ProfileName])
    weights: list[int] = Field(default_factory=list[int])
    probability: Decimal | None = Field(default=None, ge=0, le=1)
    draw: int | None = Field(default=None, ge=0, lt=2**64)
    source: Source
    admission: Admission
    choice: Choice | None = None

    @field_serializer("probability", when_used="json")
    def exact_decimal(self, value: Decimal | None) -> str | None:
        """Exact decimals remain JSON strings instead of precision-losing floats."""
        return str(value) if value is not None else None

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.version != FROZEN_VERSION:
            raise ValueError(f"Unsupported review assignment version {self.version}")
        if len(self.options) not in (0, 1, 2) or len(self.options) != len(set(self.options)):
            raise ValueError("Only the existing normal/extended pair may be assigned.")
        if self.weights and (
            len(self.options) != 2
            or len(self.weights) != 2
            or any(n < 0 for n in self.weights)
            or not any(self.weights)
        ):
            raise ValueError("Two non-negative integer weights with a positive total are required.")
        if self.source == "weighted":
            if (
                self.profile is None
                or self.probability is None
                or self.draw is None
                or not self.weights
                or self.choice is None
            ):
                raise ValueError("A weighted cohort requires its profile, probability, draw, weights and choice.")
            index = self.options.index(self.profile)
            probability = Decimal(self.weights[index]) / Decimal(sum(self.weights))
            expected = choose(
                DRAW_NAMESPACE,
                self.choice.subject,
                dict(zip(self.options, self.weights, strict=True)),
            )
            if self.choice != expected or expected.selection != self.profile or self.draw != expected.draw:
                raise ValueError("The stored general choice does not match the profile assignment.")
            # The profile probability preserves exact decimal arithmetic; the choice uses integer coordinates.
            if self.probability != probability:
                raise ValueError("Profile probability is inconsistent with its integer weights.")
        elif self.draw is not None or self.probability is not None or self.choice is not None:
            raise ValueError("An unweighted explicit profile has no random-draw fields.")
        if self.profile is None and self.source not in ("legacy_runtime", "legacy_runtime_ambient"):
            raise ValueError("Only a legacy custom runtime has no named profile.")
        if (
            self.profile is not None
            and self.profile not in self.options
            and self.source not in ("legacy_runtime", "legacy_runtime_ambient")
        ):
            raise ValueError("An explicit assigned profile must be in its configured options.")
        return self


def parse_options(value: str) -> list[ProfileName]:
    """One product profile, or one each of the product profiles, in configured order."""
    options = split(value)
    if options not in (["normal"], ["extended"], ["normal", "extended"], ["extended", "normal"]):
        raise ValueError("review_profile is normal, extended, or one each of normal|extended")
    return cast(list[ProfileName], options)


def canonical(value: str) -> str:
    return SEP.join(parse_options(value))


def parse_weights(value: str) -> tuple[int, ...]:
    """Exact integer weights; unused when just one profile is configured."""
    if not value.strip():
        raise ValueError("review_profile_weights is required; use review_profile normal to select the default")
    parts = [p.strip() for p in value.split(",")]
    if len(parts) != 2 or any(not p.isdecimal() for p in parts):
        raise ValueError("review_profile_weights is two non-negative integers, for example 75,25")
    weights = tuple(int(p) for p in parts)
    if not any(weights) or max(weights) > 10**9 or sum(weights) > 2**31:
        raise ValueError("review_profile_weights needs a positive, bounded integer quota")
    return weights


def normalise_weights(value: str) -> str:
    return ",".join(str(p) for p in parse_weights(value))


def _jsonable(value: Any) -> Any:
    return value.model_dump(mode="json") if isinstance(value, BaseModel) else json.loads(json.dumps(value))


def _runtime_configuration(rt: ReviewRuntime, selected: str | None) -> dict[str, Any]:
    """Freeze every behavior field, never credentials, paths or live status handles."""
    configured = rt
    if selected is not None:
        from strataagent.review import profiles

        configured = dataclasses.replace(rt, **dataclasses.asdict(profiles.PROFILES[selected]))
    excluded = {"gh", "workroot", "statuses", "profile", "profile_options", "profile_weights", "review_data_config"}
    excluded |= {
        "auto_large",
        "auto_followup",
        "requested_model",
        "effort_free",
        "effort_paid",
    }  # admission, not behaviour
    values = {
        field.name: _jsonable(getattr(configured, field.name))
        for field in dataclasses.fields(configured)
        if field.name not in excluded
    }
    return values


def _restore_json(value: Any, annotation: Any) -> Any:
    """Restore JSON containers using evaluated runtime annotations; do not coerce frozen scalar types."""
    origin = get_origin(annotation)
    args = get_args(annotation)
    if origin in (types.UnionType, Union):
        if value is None:
            return None
        matching = [arg for arg in args if arg is not type(None)]
        return _restore_json(value, matching[0]) if matching else value
    if origin is tuple:
        if not isinstance(value, list):
            raise TypeError("A frozen tuple must be stored as a JSON array.")
        items = cast(list[Any], value)
        if not args and value:
            raise TypeError("A frozen tuple must be empty to match its field.")
        item_types = args[:-1] if args and args[-1] is Ellipsis else args
        if args and args[-1] is not Ellipsis and len(items) != len(args):
            raise TypeError("A frozen tuple has a different length from its field.")
        return tuple(  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType]
            _restore_json(item, item_types[min(i, len(item_types) - 1)]) for i, item in enumerate(items)
        )
    if origin is list:
        if not isinstance(value, list):
            raise TypeError("A frozen list must be stored as a JSON array.")
        return [_restore_json(item, args[0] if args else Any) for item in cast(list[Any], value)]
    if origin is dict and args and args[1] is not Any:
        if not isinstance(value, dict):
            raise TypeError("A frozen mapping must be stored as a JSON object.")
        mapping = cast(dict[str, Any], value)
        return {key: _restore_json(item, args[1]) for key, item in mapping.items()}
    if annotation in (int, float, str, bool) and type(value) is not annotation:
        raise TypeError(f"A frozen {annotation.__name__} field has a different stored type.")
    return value


def seal(rt: ReviewRuntime, data: Mapping[str, Any], *, admission: Admission) -> dict[str, Any]:
    """Persist profile draw and complete behavior configuration before a stage executes."""
    raw = dict(data)
    if "review_assignment" in raw or "review_config" in raw:
        restore(rt, raw)  # validate both parts even when resuming only deterministic stages
        return raw
    options = parse_options(SEP.join(rt.profile_options)) if rt.profile_options else []
    if not options:
        options = parse_options(rt.profile) if rt.profile is not None else []
        assignment = ProfileAssignment(
            profile=rt.profile if rt.profile in ("normal", "extended") else None,
            options=options,
            source="legacy_runtime" if rt.profile is not None else "legacy_runtime_ambient",
            admission=admission,
        )
    else:
        choices: list[ProfileName] = list(options)
        weights = list(rt.profile_weights or ([50, 50] if len(choices) == 2 else []))
        if len(choices) == 1:
            weights = []
        elif len(weights) != 2:
            raise ValueError("A two-profile alternative list needs matching weights.")
        if len(choices) == 2:
            event = choose(
                DRAW_NAMESPACE,
                (str(data["repo"]), int(data["number"])),
                dict(zip(choices, weights, strict=True)),
            )
            if event.selection not in choices:
                raise ValueError("A zero-weight or missing review profile cannot be selected.")
            selected = event.selection
            total = sum(weights)
            index = choices.index(selected)
            assignment = ProfileAssignment(
                profile=selected,
                options=choices,
                weights=weights,
                probability=Decimal(weights[index]) / Decimal(total),
                draw=event.draw,
                source="weighted",
                admission=admission,
                choice=event,
            )
        else:
            selected = choices[0]
            assignment = ProfileAssignment(
                profile=selected,
                options=choices,
                source="normal" if selected == "normal" else "explicit",
                admission=admission,
            )
    return {
        **raw,
        "review_assignment": assignment.model_dump(mode="json"),
        "review_config_version": FROZEN_VERSION,
        "review_config": _runtime_configuration(rt, assignment.profile),
    }


# Fields a configuration frozen before 2026-12-31 may still name. In-place compaction and its draw were retired (agent-design `spec/tools.md`,
# "When a conversation nears its model's limit"), so a resumed or followed-up review is read without them and switches instead.
RETIRED_FIELDS = frozenset({"compaction", "context_cope", "context_cope_alts"})


# Fields added since configurations were first frozen, with what an older one meant by leaving them out.
ADDED_FIELDS: dict[str, Any] = {"switch_models": True, "context_restarts": "0"}


def restore(rt: ReviewRuntime, input_json: str | Mapping[str, Any]) -> ReviewRuntime:
    """Restore immutable behavior settings, retaining credentials, checkout root and display state."""
    raw = json.loads(input_json) if isinstance(input_json, str) else dict(input_json)
    if "review_assignment" not in raw and "review_config" not in raw:
        return dataclasses.replace(rt, profile=None, profile_options=(), profile_weights=())
    if raw.get("review_config_version") != FROZEN_VERSION:
        raise ValueError(f"Unsupported frozen review configuration {raw.get('review_config_version')!r}")
    assignment = ProfileAssignment.model_validate(raw.get("review_assignment"))
    raw_config = raw.get("review_config")
    if not isinstance(raw_config, dict):
        raise ValueError("Frozen review configuration must be a JSON object.")
    config = {**ADDED_FIELDS, **cast(dict[str, Any], raw_config)}
    required = set(_runtime_configuration(rt, assignment.profile))
    if missing := required - set(config):
        raise ValueError(f"Unsupported frozen review configuration: missing {sorted(missing)!r}")
    fields = {field.name: field for field in dataclasses.fields(rt)}
    annotations = get_type_hints(type(rt))
    values: dict[str, Any] = {}
    # What the operator allows right now is not part of the treatment: posting, and the repository checks and
    # isolation requirement in `cfg` always come from the current runtime, never from an earlier head's freeze.
    operator_owned = {"post_reviews", "cfg"}
    for name, value in config.items():
        if name in RETIRED_FIELDS or (name in operator_owned and name in fields):
            continue
        if name not in fields or name in {
            "gh",
            "workroot",
            "statuses",
            "profile",
            "profile_options",
            "profile_weights",
            "review_data_config",
        }:
            raise ValueError(f"Unsupported frozen review configuration field {name!r}")
        values[name] = _restore_json(value, annotations.get(name, fields[name].type))
    return dataclasses.replace(rt, **values, profile=assignment.profile, profile_options=(), profile_weights=())


def prepare(
    rt: ReviewRuntime,
    data: Mapping[str, Any],
    *,
    admission: Admission,
    previous: Mapping[str, Any] | None = None,
    inherit_configuration: bool = True,
) -> tuple[ReviewRuntime, dict[str, Any]]:
    """Freeze every attempt; only resume and automatic follow-ups inherit ambient-free behavior.

    An explicit retake keeps the original cohort identity, but deliberately uses the options its caller supplied.
    """
    if data.get("review_assignment") is not None or data.get("review_config") is not None:
        return restore(rt, data), seal(rt, data, admission=admission)
    inherited = dict(previous or {})
    if inherited.get("review_assignment") is not None or inherited.get("review_config") is not None:
        if inherit_configuration:
            restored = restore(rt, inherited)
            keys = ("review_assignment", "review_config_version", "review_config")
            sealed = seal(restored, {key: inherited[key] for key in keys if key in inherited}, admission=admission)
            inherited_assignment = assignment_of(sealed)
            if inherited_assignment is None:
                raise ValueError("Inherited frozen configuration has no review assignment.")
            sealed["review_assignment"] = inherited_assignment.model_copy(update={"admission": admission}).model_dump(
                mode="json"
            )
            return restored, {**dict(data), **{key: sealed[key] for key in keys}}
        # A forced/manual retake may deliberately change the comment limit or another behavior setting. That is not
        # a fresh random draw nor a licence to re-key this PR to today's experiment: retain the immutable cohort.
        assignment = assignment_of(inherited)
        if assignment is None:
            raise ValueError("A directed retake requires the inherited review assignment.")
        original = assignment.model_dump(mode="json")
        return rt, {
            **dict(data),
            "review_assignment": original,
            "review_config_version": FROZEN_VERSION,
            "review_config": _runtime_configuration(rt, None),
        }
    sealed = seal(rt, data, admission=admission)
    return restore(rt, sealed), sealed


def manual_or_new_head(
    session: Any,
    row: PrReview,
    repo: str,
    number: int,
    head: str,
    *,
    pinned: bool = False,
    allow_closed: bool = False,
    retrigger: bool = False,
) -> Admission:
    """Distinguish the PR's primary live admission from deliberate retakes and follow-up heads.

    There is one frozen cohort per PR. A later head uses the same treatment without becoming a
    second randomized observation; an explicit retake is outside the live experiment altogether.
    """
    if pinned or allow_closed or retrigger:
        return "manual_review"
    prior = previous_for(session, row, repo, number)
    if prior is None:
        return "eligible_unsettled"
    return "new_head" if prior.head_sha != head else "fresh_followup"


def assignment_of(data: Mapping[str, Any]) -> ProfileAssignment | None:
    raw = data.get("review_assignment")
    return ProfileAssignment.model_validate(raw) if raw is not None else None


def as_context(data: Mapping[str, Any]) -> dict[str, Any]:
    assignment = assignment_of(data)
    if assignment is None:
        return {}
    return {
        "review_assignment": assignment.model_dump(mode="json"),
        "review_config_version": data["review_config_version"],
        "review_config": data["review_config"],
    }


def parsed_input(input_json: str | Mapping[str, Any] | None) -> dict[str, Any]:
    raw = json.loads(input_json) if isinstance(input_json, str) else dict(input_json or {})
    if not isinstance(raw, dict):
        raise ValueError("A review pipeline input must be a JSON object.")
    return cast(dict[str, Any], raw)


def previous_for(session: Any, row: PrReview, repo: str, number: int) -> PrReview | None:
    """Locate this PR's immutable lineage only: another PR's cohort is never inherited."""
    if row.pipeline_run_id is not None:
        return row
    return session.scalars(
        select(PrReview)
        .where(PrReview.repo == repo, PrReview.number == number, PrReview.pipeline_run_id.is_not(None))
        .order_by(PrReview.id.desc())
    ).first()
