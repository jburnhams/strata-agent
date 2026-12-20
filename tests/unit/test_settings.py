import os

import pytest

from strataagent import settings


def test_defaults_and_environment_overrides(monkeypatch: pytest.MonkeyPatch):
    assert settings.models_url() == "http://127.0.0.1:8366"
    assert settings.default_model() == "claude-haiku-5-5-api"
    assert settings.default_priority() == "normal"
    monkeypatch.setenv("STRATA_AGENT_MODELS_URL", "  http://127.0.0.1:9000  ")
    monkeypatch.setenv("STRATA_AGENT_DEFAULT_MODEL", "claude-opus")
    monkeypatch.setenv("STRATA_AGENT_DEFAULT_PRIORITY", "high")
    assert settings.models_url() == "http://127.0.0.1:9000"
    assert settings.default_model() == "claude-opus"
    assert settings.default_priority() == "high"


def test_save_and_reset_in_the_settings_file():
    assert settings.SETTINGS.load() == {}
    assert settings.SETTINGS.save({"default_model": "qwen3.5"}) == {"default_model": "qwen3.5"}
    assert settings.default_model() == "qwen3.5"
    assert os.path.isfile(os.path.join(settings.SETTINGS.home(), "settings.json"))
    assert "default_model" not in settings.SETTINGS.save({"default_model": None})
    assert settings.default_model() == "claude-haiku-5-5-api"
    with pytest.raises(ValueError, match="models_url"):
        settings.SETTINGS.save({"models_url": "   "})
    assert settings.SETTINGS.allowed("default_priority") == settings.PRIORITIES


@pytest.mark.parametrize("name", ["review_settle", "review_llm_timeout"])
@pytest.mark.parametrize("bad", ["abc", "-5", "nan", "inf"])
def test_a_seconds_setting_refuses_a_value_the_poll_could_not_read(name: str, bad: str):
    # saved text that only fails at float() would break every later poll
    with pytest.raises(ValueError, match="seconds"):
        settings.SETTINGS.save({name: bad})


def test_zero_turns_the_settle_wait_off_but_a_zero_timeout_is_refused():
    settings.SETTINGS.save({"review_settle": "0"})
    assert settings.review_settle() == 0
    with pytest.raises(ValueError, match="more than zero"):
        settings.SETTINGS.save({"review_llm_timeout": "0"})


@pytest.mark.parametrize("name", ["cluster_similarity", "cluster_merge_similarity"])
@pytest.mark.parametrize("bad", ["abc", "nan", "inf", "0.2", "1.5"])
def test_a_clustering_threshold_must_be_a_number_between_a_half_and_nearly_one(name: str, bad: str):
    with pytest.raises(ValueError, match=r"0\.5 to 0\.99"):
        settings.SETTINGS.save({name: bad})


def test_a_clustering_threshold_in_range_is_kept():
    settings.SETTINGS.save({"cluster_similarity": "0.9", "cluster_merge_similarity": "0.75"})
    assert settings.cluster_similarity() == 0.9
    assert settings.cluster_merge_similarity() == 0.75
