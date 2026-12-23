"""Review effort as alternatives (`none|low|medium`), one drawn for each pull request."""

from pathlib import Path
from typing import Any

import pytest

from strataagent import acp, settings
from strataagent.review import pipeline
from strataagent.review.config import ReviewConfig
from strataagent.reviewdata import live


def runtime(tmp_path: Path, **over: Any) -> pipeline.ReviewRuntime:
    gh: Any = None
    return pipeline.ReviewRuntime(gh=gh, cfg=ReviewConfig(), workroot=tmp_path, model="test-model", **over)


def test_each_pull_request_draws_one_effort_and_keeps_it(tmp_path: Path) -> None:
    rt = runtime(tmp_path, effort_free="none|low|medium", effort_paid="none|low|medium")
    drawn = [pipeline.effort_for(rt, "free", {"repo": "a/b", "number": n}) for n in range(600)]
    assert all(150 < drawn.count(e) < 250 for e in ("none", "low", "medium"))
    assert pipeline.effort_for(rt, "free", {"repo": "a/b", "number": 0}) == drawn[0]
    cfg = live.config_of(rt, "a/b", 0)
    assert cfg["effort"] == pipeline.effort_for(rt, cfg["model"], {"repo": "a/b", "number": 0})


def test_one_effort_leaves_the_recorded_configuration_as_it_was(tmp_path: Path) -> None:
    assert "effort" not in live.config_of(runtime(tmp_path, effort_free="low"), "a/b", 1)


def test_the_setting_takes_alternatives(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STRATA_AGENT_REVIEW_EFFORT_FREE", " None | low|MEDIUM ")
    assert settings.review_effort_free() == "none|low|medium"
    monkeypatch.setenv("STRATA_AGENT_REVIEW_EFFORT_FREE", "low|huge")
    assert settings.review_effort_free() == "medium"  # a bad value is ignored, with a warning


@pytest.mark.parametrize(
    ("offered", "least"), [(["none", "low"], "none"), (["minimal", "low"], "minimal"), (["low", "high"], "low")]
)
def test_none_is_the_least_a_model_offers(offered: list[str], least: str) -> None:
    option: dict[str, Any] = {"options": [{"value": v} for v in offered]}
    assert acp._least_effort(option) == least  # pyright: ignore[reportPrivateUsage]
