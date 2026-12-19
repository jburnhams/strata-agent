"""The Lesson kind: it judges exactly as the lesson task does (same code checks, same pass rules), patches the lesson JSON
by exact replacement, and its readers call the lesson task's readers."""

import copy
from typing import Any

import pytest

from strataagent import settings
from strataagent.authoring.kind import KINDS
from strataagent.authoring.kinds import lesson as lk
from strataagent.lessons import harness
from tests.unit.test_lessons_task import LESSON, SPEC


def test_the_kind_is_registered_with_the_lesson_tasks_criteria_and_models():
    kind = KINDS["lesson"]
    assert kind.criteria == harness.CRITERIA
    assert [r.name for r in kind.readers] == ["judge", "sanity"]
    assert {r.model_key for r in kind.readers} == {"judge", "sanity"}
    assert set(lk.default_models()) == {"author", "judge", "sanity"}
    assert lk.default_models()["judge"] == settings.lesson_judge_model()
    assert "`write`" in lk.SYSTEM_PROMPT
    assert "write_lesson" not in lk.SYSTEM_PROMPT


def test_code_checks_are_the_lesson_tasks_problems_for_the_same_text():
    assert lk.code_checks(SPEC, LESSON) == [("lesson", p) for p in harness.code_problems(SPEC, LESSON)]
    wrong = copy.deepcopy(LESSON) | {"skill": "science.other"}
    got = lk.code_checks(SPEC, wrong)
    assert any("science.other" in p for _, p in got)


def test_the_artifact_must_be_an_object_and_a_patch_is_exact_replacement():
    assert lk.shape_problems(LESSON) == []
    assert lk.shape_problems({})
    assert lk.shape_problems("x")
    new, errs = lk.apply_patch(
        SPEC,
        LESSON,
        {"changes": [{"before": '"title": "What animals eat"', "after": '"title": "What animals eat up"'}]},
    )
    assert errs == []
    assert new is not LESSON
    assert new["title"] == "What animals eat up"
    assert LESSON["title"] == "What animals eat"  # the input is untouched
    same, errs = lk.apply_patch(
        SPEC, LESSON, {"changes": [{"before": "nowhere", "after": "x"}, {"before": "", "after": "x"}]}
    )
    assert same is LESSON
    assert len(errs) == 2
    assert lk.apply_patch(SPEC, LESSON, {})[1] == ["give at least one change"]
    assert lk.apply_patch(SPEC, LESSON, {"changes": [{"before": '"s1"', "after": '"s1'}]})[1]  # twice, or broken JSON
    bad, errs = lk.apply_patch(
        SPEC, LESSON, {"changes": [{"before": '"title": "What animals eat"', "after": '"title": '}]}
    )
    assert bad is LESSON
    assert "invalid JSON" in errs[0]


def test_the_readers_call_the_lesson_tasks_readers_and_pass_by_its_rules(monkeypatch: pytest.MonkeyPatch):
    seen: list[Any] = []
    monkeypatch.setattr(
        lk.lesson_readers, "judge", lambda _s, _l, *, model: seen.append(("judge", model)) or {"verdict": "pass"}
    )
    monkeypatch.setattr(
        lk.lesson_readers, "sanity", lambda _s, _l, *, model: seen.append(("sanity", model)) or {"verdict": "pass"}
    )
    assert lk.judge(SPEC, LESSON, "m1", None) == {"verdict": "pass"}
    assert lk.sanity(SPEC, LESSON, "m2", None) == {"verdict": "pass"}
    assert seen == [("judge", "m1"), ("sanity", "m2")]
    flags = dict.fromkeys(harness.SANITY_FLAGS, True)
    assert lk.sanity_passes({"verdict": "pass", **flags}) == harness.sanity_passes({"verdict": "pass", **flags})
    assert lk.sanity_passes({"verdict": "pass", **flags, "safe": False})[0] is False
    assert lk.judge_passes({"verdict": "fail"}) == harness.judge_passes({"verdict": "fail"})
