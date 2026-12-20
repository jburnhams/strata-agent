import json
from pathlib import Path

import pytest

from strataagent import cli, db, settings
from strataagent.review import config, dispatcher, runtime


@pytest.mark.parametrize(
    ("ref", "expected"),
    [
        ("octo/app#12", ("octo/app", 12)),
        ("https://github.com/octo/app/pull/12", ("octo/app", 12)),
        ("https://github.com/octo/app/pull/12/files", ("octo/app", 12)),
    ],
)
def test_parse_ref(ref: str, expected: tuple[str, int]) -> None:
    assert runtime.parse_ref(ref) == expected


@pytest.mark.parametrize("ref", ["octo/app", "octo#1", "a/b/c#1", "octo/app#x", ""])
def test_parse_ref_refuses_what_is_not_a_pull_request(ref: str) -> None:
    with pytest.raises(ValueError, match="not a pull request"):
        runtime.parse_ref(ref)


def test_config_defaults_when_the_file_is_missing_and_loads_when_present() -> None:
    assert config.load_config() == config.ReviewConfig()
    config.config_path().parent.mkdir(parents=True, exist_ok=True)
    config.config_path().write_text(
        json.dumps(
            {"mention_allow": ["jb"], "repos": {"o/r": {"conventions": "Why.", "checks": {"c": {"argv": ["make"]}}}}}
        )
    )
    cfg = config.load_config()
    assert cfg.mention_allow == ["jb"]
    assert cfg.for_repo("o/r").checks["c"].timeout_s == 300
    assert cfg.for_repo("other/repo").checks == {}
    assert cfg.require_isolation is True


def test_a_wrong_config_file_raises_rather_than_reviewing_without_its_checks(tmp_path: Path) -> None:
    bad = tmp_path / "review.json"
    bad.write_text(json.dumps({"repos": {"o/r": {"checks": {"c": {"argv": []}}}}}))
    with pytest.raises(ValueError, match="argv"):
        config.load_config(bad)


def test_runtime_reads_settings_and_overrides() -> None:
    settings.SETTINGS.save({"review_model": "m1", "review_post": "true", "review_diff_format": "unified"})
    rt = runtime.make_runtime()
    assert (rt.model, rt.post_reviews, rt.diff_format) == ("m1", True, "unified")
    over = runtime.make_runtime(post=False, model="m2", diff_format="numbered")
    assert (over.model, over.post_reviews, over.diff_format) == ("m2", False, "numbered")
    assert rt.workroot == Path(settings.SETTINGS.home()) / "review-work"
    assert rt.max_comments == 15
    settings.SETTINGS.save({"review_max_comments": "none", "review_passes": "2"})
    unlimited = runtime.make_runtime()
    assert (unlimited.max_comments, unlimited.passes) == (None, 2)


def test_posting_needs_a_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    assert not runtime.env_has_token()
    rt = runtime.make_runtime(post=True)
    with pytest.raises(ValueError, match="GITHUB_TOKEN"):
        runtime.require_token_for_post(rt)
    runtime.require_token_for_post(runtime.make_runtime(post=False))
    monkeypatch.setenv("GH_TOKEN", "t")
    assert runtime.env_has_token()


def test_review_settings_lists(monkeypatch: pytest.MonkeyPatch) -> None:
    settings.SETTINGS.save({"review_repos": ["o/a", "o/b"]})
    assert settings.review_repos() == ["o/a", "o/b"]
    monkeypatch.setenv("STRATA_AGENT_REVIEW_REPOS", "x/y,z/w")
    assert settings.review_repos() == ["x/y", "z/w"]


def test_review_list_command_on_an_empty_database(db_env: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["review", "list"]) == 0
    assert "no reviews yet" in capsys.readouterr().out
    assert cli.main(["review", "list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_review_list_command_shows_rows(db_env: str, capsys: pytest.CaptureFixture[str]) -> None:
    from strataagent.models import PrReview

    now = dispatcher._now()  # pyright: ignore[reportPrivateUsage]
    with db.session() as s:
        s.add(
            PrReview(
                repo="o/r",
                number=3,
                head_sha="a" * 40,
                status="done",
                created=now,
                updated=now,
                findings_total=2,
                findings_posted=1,
                detail="posted",
            )
        )
        s.commit()
    assert cli.main(["review", "list"]) == 0
    out = capsys.readouterr().out
    assert "o/r#3" in out
    assert "aaaaaaaa" in out
    assert "findings=2 posted=1" in out


def test_poll_without_repositories_says_what_to_set(db_env: str) -> None:
    with pytest.raises(SystemExit, match="review_repos"):
        cli.main(["review", "poll", "--dry-run"])


def test_run_with_a_bad_reference_exits_with_the_reason(db_env: str) -> None:
    with pytest.raises(SystemExit, match="not a pull request"):
        cli.main(["review", "run", "nonsense"])


def test_post_without_a_token_exits_with_the_reason(db_env: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    with pytest.raises(SystemExit, match="GITHUB_TOKEN"):
        cli.main(["review", "run", "o/r#1", "--post"])


def test_make_runtime_takes_the_details_address_from_the_setting() -> None:
    assert runtime.make_runtime().details_url == ""
    settings.SETTINGS.save({"review_details_url": "https://host.example/strata-agent/"})
    assert runtime.make_runtime().details_url == "https://host.example/strata-agent"  # the trailing slash is dropped


@pytest.mark.parametrize(
    "bad", ["host/strata-agent", "ftp://host/x", "https://", "https://host/x?y=1", "https://host/x#frag"]
)
def test_the_details_address_must_be_a_plain_http_address(bad: str) -> None:
    with pytest.raises(ValueError, match="review_details_url"):
        settings.SETTINGS.save({"review_details_url": bad})


def test_the_real_harness_defaults_to_the_small_group() -> None:
    assert settings.SETTINGS.get("review_model") == "small"


def test_bench_evals_refuse_a_paid_model_unless_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("RB_PR_JSON", "RB_REPO", "RB_OUT"):
        monkeypatch.setenv(k, "/nonexistent")
    with pytest.raises(SystemExit, match="free group only"):
        cli.main(["review", "bench", "--model", "claude-haiku-5-5-api"])
    with pytest.raises(SystemExit, match="free group only"):
        cli.main(["review", "bench", "--model", "small"])
