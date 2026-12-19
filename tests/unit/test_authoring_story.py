"""The Story kind: the story task's code checks, readers and pass rules, with the blind judge's gate applied in the reader."""

import json
from typing import Any

import pytest

from strataagent import settings
from strataagent.authoring.kind import KINDS
from strataagent.authoring.kinds import story as sk
from strataagent.stories import harness
from tests.unit.test_stories import SPEC, STORY, _reading


def test_the_kind_is_registered_with_the_story_tasks_criteria_and_models():
    kind = KINDS["story"]
    assert kind.criteria == harness.CRITERIA
    assert [r.name for r in kind.readers] == ["judge", "sanity", "structure"]
    assert [r.model_key for r in kind.readers] == ["judge", "sanity", None]
    assert sk.default_models()["judge"] == settings.story_judge_model()
    assert "`write`" in sk.SYSTEM_PROMPT
    assert "write_story" not in sk.SYSTEM_PROMPT


def test_code_checks_and_shape_are_the_story_tasks():
    assert sk.code_checks(SPEC, STORY) == list(sk.ss.code_checks(SPEC, STORY))
    assert sk.shape_problems(STORY) == []
    assert sk.shape_problems("x")
    assert json.loads(sk.canonical(STORY)) == STORY
    assert sk.canonical(STORY) != sk.canonical(STORY | {"reading_level_used": "changed"})


def test_a_patch_is_the_story_tasks_edit_and_a_failed_one_changes_nothing():
    first = STORY["paragraphs"][0]
    word = first.split()[0]
    new, errs = sk.apply_patch(
        SPEC, STORY, {"changes": [{"where": "story", "before": first, "after": first + "!", "because": "x"}]}
    )
    assert errs == []
    assert new["paragraphs"][0] == first + "!"
    assert STORY["paragraphs"][0] == first
    same, errs = sk.apply_patch(
        SPEC, STORY, {"changes": [{"where": "story", "before": "nowhere at all", "after": word, "because": "x"}]}
    )
    assert same is STORY
    assert errs


def test_the_judge_gate_needs_no_blocker_and_every_answer_as_the_key(monkeypatch: pytest.MonkeyPatch):
    readings: list[Any] = [_reading(), _reading(blockers=True), _reading(wrong=True), None]
    monkeypatch.setattr(sk.story_harness, "_models_judge", lambda _s, _a, _m: readings.pop(0))
    assert sk.judge_passes(sk.judge(SPEC, STORY, "m", None))[0] is True
    ok, why = sk.judge_passes(sk.judge(SPEC, STORY, "m", None))
    assert not ok
    assert any("blocker" in w for w in why)
    ok, why = sk.judge_passes(sk.judge(SPEC, STORY, "m", None))
    assert not ok
    assert any("differently" in w for w in why)
    with pytest.raises(RuntimeError):
        sk.judge(SPEC, STORY, "m", None)


def test_sanity_and_structure_pass_by_the_story_tasks_rules(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        sk.story_sanity, "ask", lambda _a, *, model: {"verdict": "pass", "problems": [], "model": model}
    )
    assert sk.sanity_passes(sk.sanity(SPEC, STORY, "m", None)) == (True, [])
    assert sk.sanity_passes({"verdict": "fail", "problems": ["unclear"]}) == (False, ["unclear"])
    monkeypatch.setattr(sk.story_harness, "_models_structure", lambda _a: {"score": 0.95, "problems": []})
    assert sk.structure_passes(sk.structure(SPEC, STORY, "", None)) == (True, [])
    ok, why = sk.structure_passes({"score": 0.5, "problems": ["a cause is missing"]})
    assert not ok
    assert "0.50" in why[0]
    assert "a cause is missing" in why[1]
