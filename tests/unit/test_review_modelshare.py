import pytest

from strataagent import settings
from strataagent.review import modelshare

MIX = "small=50,glm-5.3-opencode-go-api=50"


def test_plain_id_is_itself() -> None:
    assert modelshare.parse("small") == [("small", 1)]
    assert modelshare.pick("free:muse-ember-1.1-api", {"repo": "a/b", "number": 1}) == "free:muse-ember-1.1-api"
    assert modelshare.canonical("small") == "small"


def test_weighted_parse_and_canonical() -> None:
    assert modelshare.parse(" small = 3 ; glm-5.3-opencode-go-api=1% ") == [
        ("small", 3),
        ("glm-5.3-opencode-go-api", 1),
    ]
    assert modelshare.canonical("small=3;glm=1") == "small=3,glm=1"


@pytest.mark.parametrize("bad", ["", " , ", "small=x", "small=-1", "=5", "a=1,b", "a=0,b=0"])
def test_bad_specs(bad: str) -> None:
    with pytest.raises(ValueError, match="review_model"):
        modelshare.parse(bad)


def test_pick_is_stable_per_pr_and_follows_weights() -> None:
    picks = [modelshare.pick(MIX, {"repo": "o/r", "number": n}) for n in range(1000)]
    assert picks == [modelshare.pick(MIX, {"repo": "o/r", "number": n}) for n in range(1000)]
    assert 400 < picks.count("small") < 600
    assert set(picks) == {"small", "glm-5.3-opencode-go-api"}


def test_zero_weight_never_drawn_and_all_in() -> None:
    spec = "small=0,glm=1"
    assert {modelshare.pick(spec, {"repo": "o/r", "number": n}) for n in range(200)} == {"glm"}
    assert {modelshare.pick("small=1,glm=0", {"repo": "o/r", "number": n}) for n in range(200)} == {"small"}


def test_setting_normaliser_accepts_and_rejects() -> None:
    assert settings._review_model(" " + MIX + " ") == MIX  # pyright: ignore[reportPrivateUsage]
    assert settings._review_model("small") == "small"  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(ValueError, match="review_model"):
        settings._review_model("small=x")  # pyright: ignore[reportPrivateUsage]
