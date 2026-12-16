from pathlib import Path
from typing import Any, cast

import pytest

from strataagent import settings
from strataagent.review import modelshare, pipeline
from strataagent.review.pipeline import ReviewRuntime
from strataagent.reviewdata import live

MIX = "small|glm-5.3-opencode-go-api"


def test_plain_id_is_itself() -> None:
    assert modelshare.parse("small") == ["small"]
    assert modelshare.pick("free:muse-ember-1.1-api", {"repo": "a/b", "number": 1}) == "free:muse-ember-1.1-api"
    assert modelshare.canonical(" small ") == "small"


def test_alternatives_parse_and_canonical() -> None:
    assert modelshare.parse(" small | glm-5.3-opencode-go-api ") == ["small", "glm-5.3-opencode-go-api"]
    assert modelshare.canonical("small|glm") == "small|glm"


@pytest.mark.parametrize("bad", ["", "|", "small|", "|glm"])
def test_an_empty_alternative_is_refused(bad: str) -> None:
    with pytest.raises(ValueError, match="review_model"):
        modelshare.parse(bad)


def test_pick_is_stable_per_pr_and_equal() -> None:
    picks = [modelshare.pick(MIX, {"repo": "o/r", "number": n}) for n in range(1000)]
    assert picks == [modelshare.pick(MIX, {"repo": "o/r", "number": n}) for n in range(1000)]
    assert 400 < picks.count("small") < 600
    assert set(picks) == {"small", "glm-5.3-opencode-go-api"}


def test_a_model_named_twice_is_twice_as_likely() -> None:
    picks = [modelshare.pick("a|a|b", {"repo": "o/r", "number": n}) for n in range(3000)]
    assert 1800 < picks.count("a") < 2200


def test_setting_normaliser_accepts_and_rejects() -> None:
    assert settings._review_model(" " + MIX + " ") == MIX  # pyright: ignore[reportPrivateUsage]
    assert settings._review_model("small") == "small"  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(ValueError, match="review_model"):
        settings._review_model("small|")  # pyright: ignore[reportPrivateUsage]


def test_the_recorded_configuration_is_the_model_the_pull_request_drew() -> None:
    rt = ReviewRuntime.__new__(ReviewRuntime)
    rt.model = MIX
    rt.tool_shares = {}
    rt.tool_reveal = {}
    rt.tool_shares_alts = []
    rt.tool_reveal_alts = []
    rt.passes = 1
    models = {live.config_of(rt, "o/r", n)["model"] for n in range(100)}
    assert models == {"small", "glm-5.3-opencode-go-api"}
    assert live.config_of(rt, "o/r", 5)["model"] == modelshare.pick(MIX, {"repo": "o/r", "number": 5})
    assert "tool_reveal" not in live.config_of(rt, "o/r", 5)  # no split of the tools: earlier configuration ids stay
    rt.tool_reveal_alts = [{}, {"History": "deferred"}]
    assert "tool_reveal" in live.config_of(rt, "o/r", 5)
    assert pipeline.reveal_for(rt, {"repo": "o/r", "number": 5}) == live.config_of(rt, "o/r", 5)["tool_reveal"]


def test_the_review_stage_runs_each_pull_request_on_the_model_it_drew(tmp_path: Path) -> None:
    rt = ReviewRuntime(gh=cast(Any, None), cfg=cast(Any, None), workroot=tmp_path, model=MIX)
    stage = pipeline.review_stage(rt)
    data = {"repo": "o/r", "head_sha": "h", "envelope": "e", "followup": None}
    models = {stage.build_spec({**data, "number": n}).model for n in range(100)}
    assert models == {"small", "glm-5.3-opencode-go-api"}
    assert all(
        stage.build_spec({**data, "number": 7}).model == modelshare.pick(MIX, {"repo": "o/r", "number": 7})
        for _ in range(3)
    )
