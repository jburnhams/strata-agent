"""Where optional review methods and extra feature groups plug in, so a new one is a registration and not a change here.

A **method** is anything a review can switch on beyond the base configuration (a per-repository review guide, a
compatibility pass, a test-adequacy check): it registers a name and a function that says whether a given review runtime
uses it. Active methods are listed in the logged configuration (`config_json["methods"]`) and appended to `config_id`, so
the selector sees "this review used method X" as part of the arm and as a feature.

A **feature group** is a function from a stored pull request to a dictionary of features; registered groups are computed
with the built-in ones (`enrich.full_features`) and named in the record's `groups`. A group that raises is recorded in
`group_errors` and the rest of the record is kept: one broken extractor must not cost a pull request its features.

Neither registry is used by anything yet: the repository review guide (agent-design `spec/review.md` §4c) is built
separately and will register a method `repo_guide` and a group saying whether a guide covers the changed paths."""

from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from strataagent.models import RdPr

MethodActive = Callable[[Any], bool]
FeatureGroup = Callable[[Session, RdPr], dict[str, Any]]

METHODS: dict[str, MethodActive] = {}
FEATURE_GROUPS: dict[str, FeatureGroup] = {}


def register_method(name: str, active: MethodActive) -> None:
    """Make `name` a known review method; `active(runtime)` says whether that runtime uses it."""
    METHODS[name] = active


def register_feature_group(name: str, compute: FeatureGroup) -> None:
    """Add a feature group computed for every pull request from now on (rows already stored need `features --recompute`)."""
    FEATURE_GROUPS[name] = compute


def active_methods(rt: Any) -> list[str]:
    """Names of the registered methods the runtime uses, sorted; one that raises counts as not active."""
    return [name for name, active in sorted(METHODS.items()) if _uses(active, rt)]


def _uses(active: MethodActive, rt: Any) -> bool:
    try:
        return bool(active(rt))
    except Exception:
        return False
