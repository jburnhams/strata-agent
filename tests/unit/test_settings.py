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
