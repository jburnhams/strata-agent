"""Per-tool availability (`review_tool_shares`, review/shares.py): the setting, the draw, and the tools a review is offered."""

import pytest

from strataagent import settings
from strataagent.review import shares, toolnotes
from strataagent.tools import ToolSpec


def _head(n: int) -> dict[str, object]:
    return {"repo": "o/r", "number": n, "head_sha": f"{n:040x}"}


def _tool(name: str) -> ToolSpec:
    return ToolSpec(name=name, description="", parameters={}, handler=lambda _c, _a: None)  # type: ignore[arg-type,return-value]


def test_the_setting_is_name_percent_pairs() -> None:
    assert shares.parse("") == {}
    assert shares.parse("History=50, run_python=10%;Grep = 0") == {"History": 50, "run_python": 10, "Grep": 0}
    assert shares.canonical("run_python=10,History=50") == "History=50,run_python=10"
    assert settings.SETTINGS.get("review_tool_shares") == ""
    for bad in ("History", "History=", "History=101", "History=-1", "History=ten", "=5", "Hi story=5", "History=2.5"):
        with pytest.raises(ValueError, match="review_tool_shares"):
            shares.parse(bad)


def test_the_draw_is_per_head_and_tool_and_a_larger_share_keeps_every_head_of_a_smaller_one() -> None:
    heads = [_head(n) for n in range(1, 401)]
    assert not any(shares.on("History", {"History": 0}, h) for h in heads)
    assert all(shares.on("History", {"History": 100}, h) for h in heads)
    got = sum(shares.on("History", {"History": 25}, h) for h in heads)
    assert 70 <= got <= 130  # about a quarter of 400
    assert [shares.on("History", {"History": 25}, h) for h in heads] == [
        shares.on("History", {"History": 25}, h) for h in heads
    ]
    assert all(shares.on("History", {"History": 10}, h) <= shares.on("History", {"History": 30}, h) for h in heads)
    both = [(shares.on("History", {"History": 50}, h), shares.on("Grep", {"Grep": 50}, h)) for h in heads]
    assert len(set(both)) == 4  # two tools are drawn independently
    assert shares.draw("ReadFile", heads[0]) == shares.draw("read_file", heads[0])  # spellings of one name


def test_tools_without_a_share_are_always_offered_and_complete_never_withheld() -> None:
    names = ["ReadFile", "Grep", "History", "run_python", "get_python_docs", "Complete"]
    tools = [_tool(n) for n in names]
    head = _head(1)
    default = shares.effective({})
    assert [t.name for t in shares.apply(tools, default, head)] == [
        "ReadFile",
        "Grep",
        "History",
        "Complete",
    ]  # run_python is off unless given a share
    forced = shares.effective({}, force=["run_python"])
    assert [t.name for t in shares.apply(tools, forced, head)] == names
    none = shares.effective({"History": 0, "Complete": 0, "Grep": 100})
    assert [t.name for t in shares.apply(tools, none, head)] == ["ReadFile", "Grep", "Complete"]
    assert shares.draws({"History": 0, "Grep": 100}, head) == {"Grep": True, "History": False}
    alias = {"run_python": 100}
    assert [t.name for t in shares.apply([_tool("run_javascript"), _tool("get_javascript_docs")], alias, head)] == [
        "run_javascript",
        "get_javascript_docs",
    ]


def test_a_share_that_names_no_tool_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    shares.apply([_tool("ReadFile")], {"Histroy": 50}, _head(1))
    assert "Histroy" in caplog.text


def test_a_spelling_of_a_default_tool_replaces_the_default() -> None:
    assert shares.on("run_python", shares.effective({"run_javascript": 100}), _head(1))
    assert shares.on("run_python", shares.effective({"RunPython": 100}), _head(1))
    assert not shares.on("run_python", shares.effective({}), _head(1))
    assert len(shares.effective({"RunPython": 100, "run_python": 0})) == len(
        shares.DEFAULT_SHARES
    )  # one entry for `run_python`, however it was spelt


def test_the_run_records_run_python_as_offered_only_when_a_runner_can_reach_the_checkout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from strataagent import sandbox
    from strataagent.review import pipeline

    now = shares.effective({"run_python": 100, "History": 100})
    monkeypatch.setattr(sandbox, "hosted", lambda *_: False)
    off = dict.fromkeys(shares.DEFAULT_SHARES, False)
    assert pipeline.offered(now, _head(1)) == {**off, "History": True, "run_python": False}
    monkeypatch.setattr(sandbox, "hosted", lambda *_: True)
    assert pipeline.offered(now, _head(1)) == {**off, "History": True, "run_python": True}


def test_replay_arms_carry_their_tool_shares() -> None:
    from strataagent.reviewdata.replay import Arm

    plain = Arm(name="a", model="m", passes=1, max_comments=15)
    shared = Arm(name="a", model="m", passes=1, max_comments=15, tool_shares=(("History", 0),))
    assert "tool_shares" not in plain.config()  # earlier arms keep their configuration
    assert shared.config()["tool_shares"] == {"History": 0}


def test_a_tool_note_is_in_the_prompt_only_when_the_tool_is_offered() -> None:
    from strataagent.review import toolnotes
    from strataagent.review.envelope import SYSTEM_PROMPT

    assert "History gives" not in SYSTEM_PROMPT
    head = _head(1)
    on = toolnotes.text(shares.effective({}), head)
    assert "History gives" in on
    assert "run_python" not in on  # off unless given a share
    off = toolnotes.text(shares.effective({"History": 0}), head)
    assert "History gives" not in off
    assert toolnotes.is_offered("History", shares.effective({}), head)
    assert not toolnotes.is_offered("history", shares.effective({"History": 0}), head)


def test_the_draw_follows_the_pull_request_not_its_head() -> None:
    a = {"repo": "o/r", "number": 7, "head_sha": "a" * 40}
    b = {"repo": "o/r", "number": 7, "head_sha": "b" * 40}  # a follow-up on a later push
    assert shares.draw("History", a) == shares.draw("History", b)
    assert (
        len({shares.draw("History", {**a, "number": n}) for n in range(1, 40)}) > 5
    )  # other pull requests draw differently


def test_report_problem_is_off_by_default_and_a_share_offers_it_to_that_part_of_the_pull_requests() -> None:
    heads = [_head(n) for n in range(1, 400)]
    assert not any(shares.on("ReportProblem", shares.effective({}), h) for h in heads)
    some = sum(shares.on("ReportProblem", shares.effective({"ReportProblem": 10}), h) for h in heads)
    assert 15 < some < 70  # about a tenth of 399
    assert all(shares.on("ReportProblem", shares.effective({"reportproblem": 100}), h) for h in heads)
    # its note reaches the prompt only for a pull request that is offered it
    now = shares.effective({"ReportProblem": 100})
    assert "ReportProblem files a problem" in toolnotes.text(now, _head(1))
    assert "ReportProblem files a problem" not in toolnotes.text(shares.effective({}), _head(1))
