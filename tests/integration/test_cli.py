import json
from collections.abc import Callable
from pathlib import Path

from strata_python.testing import CliResult

from strataagent import settings

Cli = Callable[..., CliResult]


def test_doctor_reports_the_environment(cli: Cli):
    r = cli("doctor", check=False)
    assert "strata-agent 0.1.0" in r.stdout
    assert "sqlalchemy" in r.stdout
    assert r.code == 0


def test_runs_live_in_the_fallback_database_in_the_app_home(cli: Cli):
    rec = json.loads(cli("run", "Vectorise plate 1", "--priority", "high", "--json").stdout)
    assert (rec["id"], rec["status"], rec["priority"]) == (1, "queued", "high")
    assert (Path(settings.SETTINGS.home()) / "strata-agent.db").is_file()
    assert [r["id"] for r in json.loads(cli("runs", "--json").stdout)] == [1]
    assert "run_started" in cli("trace", "1").stdout


def test_settings_are_viewed_and_updated_from_the_command_line(cli: Cli):
    assert "default_priority = high" in cli("set", "default_priority", "HIGH").stdout
    assert (
        cli("set", "default_priority", "asap", check=False).stderr
        == "default_priority: must be one of urgent, high, normal, low\n"
    )
    assert "default_priority = normal" in cli("set", "default_priority", "default").stdout
    assert cli("set", "nope", "x", check=False).code != 0


def test_the_committed_schema_check_passes(cli: Cli):
    assert cli("openapi", "--check").code == 0


def test_the_command_line_runs_as_a_real_process(cli_subprocess: Cli):
    assert "strata-agent 0.1.0" in cli_subprocess("doctor").stdout
    assert "queued run #1" in cli_subprocess("run", "Subprocess run").stdout
    assert "#1" in cli_subprocess("runs").stdout


def test_repin_only_accepts_a_run_refused_for_a_changed_tool_list(cli: Cli):
    cli("run", "Plain task")
    refused = cli("repin", "1", check=False)
    assert refused.code != 0
    assert "nothing to re-pin" in refused.stderr
    missing = cli("repin", "99", check=False)
    assert missing.code != 0
    assert "There is no run 99." in missing.stderr


def test_review_list_and_poll_without_repositories(cli, cli_subprocess) -> None:  # type: ignore[no-untyped-def]
    assert "no reviews yet" in cli("review", "list").stdout
    assert cli_subprocess("review", "list", "--json").stdout.strip() == "[]"
    failed = cli("review", "poll", "--dry-run", check=False)
    assert failed.code != 0
    assert "review_repos" in failed.stderr + failed.stdout
    both = cli("review", "poll", "--dry-run", "--post", check=False)
    assert both.code != 0
    assert "contradict" in both.stderr + both.stdout
