"""`acp_concurrency`: places shared by every process, held only while an agent works."""

import sys
from pathlib import Path

import pytest

from strataagent import acp_gate

if sys.platform == "win32":
    pytest.skip("places need POSIX file locks", allow_module_level=True)


def test_a_full_harness_or_agent_has_no_place(tmp_path: Path):
    places = acp_gate.Places({"claude-code": 2, "claude-code/haiku": 1}, tmp_path)
    other = acp_gate.Places(places.limits, tmp_path)
    with places.take("claude-code/haiku") as first:
        assert first
        with other.take("claude-code/haiku") as again:
            assert not again
        with other.take("claude-code/sonnet") as sonnet:
            assert sonnet
            with places.take("claude-code/opus") as third:
                assert not third
    with other.take("claude-code/haiku") as freed:
        assert freed
    with places.take("codex/x") as unlimited:
        assert unlimited


def test_the_setting_is_name_and_number_pairs():
    assert acp_gate.parse_concurrency(" claude-code=4, codex/x=1 ") == {"claude-code": 4, "codex/x": 1}
    assert acp_gate.parse_concurrency("") == {}
    for bad in ("claude-code", "=2", "a=0", "a=x"):
        with pytest.raises(ValueError, match="acp_concurrency"):
            acp_gate.parse_concurrency(bad)
