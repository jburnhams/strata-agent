"""Immutable PR-keyed review assignment; no live traffic is enabled here."""

import json
from pathlib import Path
from typing import Any

import pytest
from strata_python.http_server import ScriptedServer

from strataagent import settings
from strataagent.review import config, policy
from tests.utils.gitfixtures import Remote, make_remote
from tests.utils.review_fixtures import runtime


@pytest.fixture
def remote(tmp_path: Path) -> Remote:
    return make_remote(tmp_path)


def named_runtime(server: ScriptedServer, remote: Remote, tmp_path: Path, **over: Any) -> Any:
    # Most review tests intentionally use an explicitly constructed custom runtime.
    return runtime(
        server,
        remote,
        tmp_path,
        **{"profile": "normal", "profile_options": (("normal",) if not over.get("profile_options") else ()), **over},
    )


def test_only_the_existing_profile_pair_and_bounded_weights_are_valid() -> None:
    for value in ("normal", "extended", "normal|extended"):
        settings.SETTINGS.save({"review_profile": value})
        assert settings.review_profile() in ("normal", "extended", "normal|extended")
    for value in ("", "Normal", "deluxe", "normal,extended", "normal|normal", "normal|extended|deluxe"):
        with pytest.raises(ValueError, match="review_profile"):
            settings.SETTINGS.save({"review_profile": value})
    for value, expected in (("75,25", (75, 25)), ("0,100", (0, 100)), ("100,0", (100, 0)), (" 3 , 1 ", (3, 1))):
        settings.SETTINGS.save({"review_profile_weights": value})
        assert settings.review_profile_weights() == expected
    for value in ("", "0,0", "50.0,50.0", "50,50,0", "-1,100", "10000000000,1", "no"):
        with pytest.raises(ValueError, match="review_profile_weights"):
            settings.SETTINGS.save({"review_profile_weights": value})


def test_default_settings_resolve_to_normal_without_randomising_custom_runtimes(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    from strataagent.review import runtime as production

    made = production.make_runtime()
    assert (made.profile, made.profile_options, made.profile_weights) == ("normal", ("normal",), (75, 25))
    ordinary = named_runtime(http_server, remote, tmp_path)
    sealed = policy.seal(ordinary, {"repo": "octo/app", "number": 3}, admission="eligible_settled")
    assert sealed["review_assignment"]["source"] == "normal"
    custom = policy.seal(
        runtime(http_server, remote, tmp_path), {"repo": "octo/app", "number": 3}, admission="manual_review"
    )
    assert custom["review_assignment"]["profile"] is None
    assert custom["review_assignment"]["source"] == "legacy_runtime_ambient"


def test_custom_normal_only_settings_and_an_explicit_model_survive_first_execution_preparation() -> None:
    from strataagent.review import runtime as production

    settings.SETTINGS.save(
        {
            "review_passes": "3",
            "review_max_comments": "7",
            "review_large_max_comments": "9",
            "review_split_chars": "5000",
        }
    )
    made = production.make_runtime(model="explicit-model")
    prepared, sealed = policy.prepare(made, {"repo": "octo/app", "number": 3}, admission="manual_review")

    # The existing settings remain an explicitly custom legacy observation, not a silently rewritten normal arm.
    assert sealed["review_assignment"]["source"] == "legacy_runtime_ambient"
    assert (prepared.passes, prepared.max_comments, prepared.large_max_comments, prepared.split_chars) == (
        3,
        7,
        9,
        5000,
    )
    assert prepared.model == sealed["review_config"]["model"] == "explicit-model"


def test_weighted_assignment_is_pr_stable_head_and_sha_independent_and_exact(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    rt = named_runtime(http_server, remote, tmp_path, profile_options=("normal", "extended"), profile_weights=(0, 100))
    first = policy.seal(rt, {"repo": "octo/app", "number": 3, "head_sha": "a" * 40}, admission="eligible_unsettled")
    second = policy.seal(rt, {"repo": "octo/app", "number": 3, "head_sha": "b" * 40}, admission="eligible_unsettled")
    other = policy.seal(rt, {"repo": "octo/app", "number": 4, "head_sha": "a" * 40}, admission="eligible_unsettled")
    assert first["review_assignment"] == second["review_assignment"]
    assert first["review_config"]["passes"] == 2
    assert first["review_assignment"]["probability"] == "1"
    assert (
        first["review_assignment"]["draw"]
        == policy.ProfileAssignment.model_validate(first["review_assignment"]).draw
        == policy.ProfileAssignment.model_validate(first["review_assignment"]).choice.draw
    )
    assert other["review_assignment"]["draw"] != first["review_assignment"]["draw"]
    with pytest.raises(ValueError, match="general choice"):
        policy.ProfileAssignment.model_validate({**first["review_assignment"], "profile": "normal"})


def test_frozen_configuration_and_agent_context_survive_changed_settings_and_resume(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    original = named_runtime(
        http_server,
        remote,
        tmp_path,
        profile_options=("normal", "extended"),
        profile_weights=(0, 100),
        context_limits=(("free", 100_000),),
        tool_reveal={"History": "brief"},
        tool_shares={"SearchManager": 75},
    )
    sealed = policy.seal(original, {"repo": "octo/app", "number": 3}, admission="eligible_unsettled")
    context = policy.as_context(sealed)
    assert context == {
        "review_assignment": sealed["review_assignment"],
        "review_config_version": 1,
        "review_config": sealed["review_config"],
    }
    changed = named_runtime(
        http_server,
        remote,
        tmp_path,
        **{"model": "ambient-model"},
        passes=9,
        tool_reveal={},
        tool_shares={"SearchManager": 25},
        cfg=config.ReviewConfig(mention_allow=["different-owner"]),
    )
    restored, inherited = policy.prepare(changed, {}, admission="fresh_followup", previous=sealed)
    assert inherited["review_assignment"] == {**sealed["review_assignment"], "admission": "fresh_followup"}
    assert inherited["review_config"] == sealed["review_config"]
    assert restored.passes == 2
    assert restored.model == "test-model"
    assert restored.context_limits == [("free", 100_000)]
    assert restored.tool_reveal == {"History": "brief"}
    assert restored.tool_shares == {"SearchManager": 75}
    # Who may trigger checks is the operator's current setting, not part of the frozen treatment.
    assert restored.cfg.mention_allow == ["different-owner"]
    assert json.loads(json.dumps(inherited)) == inherited


def test_an_explicit_retake_keeps_its_cohort_but_not_ambient_or_an_old_runtime(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    before = named_runtime(
        http_server, remote, tmp_path, profile_options=("normal", "extended"), profile_weights=(0, 100)
    )
    first = policy.seal(before, {"repo": "octo/app", "number": 7}, admission="eligible_unsettled")
    changed = named_runtime(http_server, remote, tmp_path, passes=1, max_comments=None, model="explicitly-new")
    retaken, again = policy.prepare(
        changed,
        {"repo": "octo/app", "number": 7, "head_sha": "a" * 40},
        admission="manual_review",
        previous=first,
        inherit_configuration=False,
    )
    assert again["review_assignment"] == first["review_assignment"]
    assert (retaken.passes, retaken.max_comments, retaken.model) == (1, None, "explicitly-new")
    assert again["review_config"]["max_comments"] is None
    followed, followup = policy.prepare(
        changed, {}, admission="fresh_followup", previous=first, inherit_configuration=True
    )
    assert followed.passes == 2
    assert followup["review_config"] == first["review_config"]


def test_policy_rejects_malformed_freezes_and_unsupported_fields(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    rt = named_runtime(http_server, remote, tmp_path, **{"model": "free"})
    assert policy.restore(rt, {}).model == "free"
    with pytest.raises(ValueError, match="Unsupported frozen review configuration"):
        policy.restore(rt, {"review_config": {}, "review_assignment": {}})
    valid = policy.seal(named_runtime(http_server, remote, tmp_path), {}, admission="eligible_settled")
    with pytest.raises(ValueError, match="Unsupported frozen review configuration"):
        policy.restore(rt, {**valid, "review_config": {}})
    with pytest.raises(ValueError, match="Unsupported frozen review configuration field"):
        policy.restore(rt, {**valid, "review_config": {**valid["review_config"], "workroot": "/"}})
    with pytest.raises(TypeError, match="stored type"):
        policy.restore(rt, {**valid, "review_config": {**valid["review_config"], "passes": "2"}})
    with pytest.raises(ValueError, match="JSON object"):
        policy.parsed_input("[]")
    assert policy.assignment_of({}) is None
    assert policy.as_context({}) == {}
    with pytest.raises(ValueError, match="Input should be 'normal' or 'extended'"):
        policy.ProfileAssignment.model_validate(
            {**valid["review_assignment"], "profile": "deluxe", "options": ["deluxe"]}
        )
    malformed = named_runtime(http_server, remote, tmp_path, profile_options=("deluxe",))
    with pytest.raises(ValueError, match="review_profile"):
        policy.seal(malformed, {"repo": "octo/app", "number": 3}, admission="manual_review")
    with pytest.raises(ValueError, match="configuration 99"):
        policy.restore(rt, {**valid, "review_config_version": 99})
    with pytest.raises(ValueError, match="Unsupported review assignment version"):
        policy.ProfileAssignment.model_validate({**valid["review_assignment"], "version": 99})
    with pytest.raises(ValueError, match="JSON object"):
        policy.restore(rt, {**valid, "review_config": None})
    with pytest.raises(ValueError, match="directed retake requires"):
        policy.prepare(
            rt,
            {},
            admission="manual_review",
            previous={**valid, "review_assignment": None},
            inherit_configuration=False,
        )
    # A configuration frozen before in-place compaction was retired still restores, without it.
    old = {**valid["review_config"], "compaction": [80_000, 4], "context_cope": "compact", "context_cope_alts": []}
    assert (
        policy.restore(rt, {**valid, "review_config": old}).context_limits == policy.restore(rt, valid).context_limits
    )
    for field, value, message in [
        ("context_limits", {}, "frozen list"),
        ("tool_shares", [], "frozen mapping"),
    ]:
        with pytest.raises(TypeError, match=message):
            policy.restore(rt, {**valid, "review_config": {**valid["review_config"], field: value}})
    mismatched = named_runtime(
        http_server, remote, tmp_path, profile_options=("normal", "extended"), profile_weights=(100,)
    )
    with pytest.raises(ValueError, match="matching weights"):
        policy.seal(mismatched, {"repo": "octo/app", "number": 3}, admission="manual_review")
    with pytest.raises(ValueError, match="valid dictionary or instance of ProfileAssignment"):
        policy.prepare(rt, {}, admission="eligible_unsettled", previous={**valid, "review_assignment": None})
    with pytest.raises(TypeError, match="frozen int"):
        policy.restore(rt, {**valid, "review_config": {**valid["review_config"], "tool_shares": {"Grep": 0.5}}})
    impossible = named_runtime(
        http_server, remote, tmp_path, profile_options=("normal", "extended"), profile_weights=(0, 0)
    )
    with pytest.raises(ValueError, match="zero-weight or missing"):
        policy.seal(impossible, {"repo": "octo/app", "number": 3}, admission="manual_review")


def test_assignment_rejects_inconsistent_probabilities_and_implicit_fallbacks(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    rt = named_runtime(http_server, remote, tmp_path)
    base = policy.seal(rt, {}, admission="manual_review")["review_assignment"]
    for changed, message in [
        ({"options": ["normal", "normal"]}, "normal/extended pair"),
        ({"options": ["normal", "extended"], "weights": [100]}, "positive total"),
        ({"draw": 0}, "unweighted explicit profile"),
        ({"profile": None, "options": []}, "legacy custom runtime"),
        ({"options": ["extended"]}, "configured options"),
        ({"source": "weighted", "options": ["normal", "extended"], "weights": [50, 50]}, "weighted cohort"),
    ]:
        with pytest.raises(ValueError, match=message):
            policy.ProfileAssignment.model_validate({**base, **changed})
    weighted_rt = named_runtime(
        http_server, remote, tmp_path, profile_options=("normal", "extended"), profile_weights=(0, 100)
    )
    weighted = policy.seal(weighted_rt, {"repo": "octo/app", "number": 3}, admission="eligible_unsettled")[
        "review_assignment"
    ]
    with pytest.raises(ValueError, match="probability is inconsistent"):
        policy.ProfileAssignment.model_validate({**weighted, "probability": "0.5"})


def test_restoring_a_frozen_review_keeps_the_current_posting_and_isolation_permissions(
    http_server: ScriptedServer, remote: Remote, tmp_path: Path
) -> None:
    posting = named_runtime(
        http_server, remote, tmp_path, post_reviews=True, cfg=config.ReviewConfig(require_isolation=False)
    )
    sealed = policy.seal(posting, {"repo": "octo/app", "number": 4}, admission="eligible_unsettled")
    current = named_runtime(
        http_server, remote, tmp_path, post_reviews=False, cfg=config.ReviewConfig(require_isolation=True)
    )
    restored = policy.restore(current, sealed)
    assert restored.post_reviews is False
    assert restored.cfg.require_isolation is True
