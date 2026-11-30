from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from strataagent import artifacts
from strataagent.tools import ToolContext, ToolGroup, ToolOverride, ToolResult, ToolSpec, make_complete_tool


def _echo_tool() -> ToolSpec:
    def _handle(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        if args.get("boom"):
            raise RuntimeError("kaboom")
        return ToolResult(
            text=f"n={args.get('count')} mode={args.get('mode')} flag={args.get('flag')} ratio={args.get('ratio')}"
        )

    return ToolSpec(
        name="echo",
        description="Echo arguments",
        parameters={
            "type": "object",
            "properties": {
                "count": {"type": "integer"},
                "ratio": {"type": "number"},
                "flag": {"type": "boolean"},
                "mode": {"type": "string"},
                "project": {"type": "string"},
            },
            "required": ["count", "project"],
        },
        handler=_handle,
        aliases={"n": "count"},
    )


def test_tool_group_overrides_normalisation_and_structural_gates(db_session: Session, tmp_path: Path):
    group = ToolGroup(
        [_echo_tool(), make_complete_tool()],
        overrides={
            "echo": ToolOverride(
                rename="Echo",
                description="Custom echo",
                fixed_args={"project": "strata"},
                allowed_values={"mode": ["fast", "clean"]},
            )
        },
    )
    schemas = group.advertised_schemas()
    echo_schema = next(s for s in schemas if s["function"]["name"] == "Echo")
    assert echo_schema["function"]["description"] == "Custom echo"
    assert "project" not in echo_schema["function"]["parameters"]["properties"]
    assert echo_schema["function"]["parameters"]["required"] == ["count"]
    assert echo_schema["function"]["parameters"]["properties"]["mode"]["enum"] == ["fast", "clean"]

    endings = group.advertised_schemas(endings_only=True)
    assert [s["function"]["name"] for s in endings] == ["Complete"]

    ctx = ToolContext(session=db_session, run_id=1, artifact_root=tmp_path)
    # Tolerant coercion + alias normalisation
    res = group.execute(ctx, "Echo", {"n": "42", "ratio": "1.5", "flag": "true", "mode": "fast", "project": "evil"})
    assert not res.is_error
    assert res.normalisations == 4
    assert res.text == "n=42 mode=fast flag=True ratio=1.5"

    # Non-coercible strings are left untouched
    bad_num = group.execute(ctx, "Echo", {"count": "not-an-int", "ratio": "nope", "flag": "maybe", "mode": "clean"})
    assert not bad_num.is_error
    assert bad_num.normalisations == 0

    # Allowed values enforced structurally
    denied = group.execute(ctx, "Echo", {"count": 1, "mode": "illegal"})
    assert denied.is_error
    assert "must be one of" in denied.text

    # Endings-only gate blocks non-ending tools
    blocked = group.execute(ctx, "Echo", {"count": 1}, endings_only=True)
    assert blocked.is_error
    assert "budget exhausted" in blocked.text

    # Unknown and hidden tools are rejected
    assert group.execute(ctx, "Missing", {}).is_error
    group.add(
        ToolSpec(name="secret", description="hidden", parameters={}, handler=lambda _c, _a: ToolResult("x")),
        ToolOverride(visibility="hidden"),
    )
    assert group.execute(ctx, "secret", {}).is_error
    assert all(s["function"]["name"] != "secret" for s in group.advertised_schemas())

    # Exceptions inside handlers become structured tool errors
    err = group.execute(ctx, "Echo", {"count": 1, "boom": True})
    assert err.is_error
    assert "kaboom" in err.text

    with pytest.raises(ValueError, match="Duplicate tool name"):
        group.add(_echo_tool(), ToolOverride(rename="Echo"))


def test_tool_group_offloads_oversized_text_to_artifacts(db_session: Session, tmp_path: Path):
    big_tool = ToolSpec(
        name="dump",
        description="Dump big text",
        parameters={"type": "object", "properties": {}},
        handler=lambda _c, _a: ToolResult(text="\n".join(f"row {i}" for i in range(100))),
    )
    group = ToolGroup([big_tool], max_result_chars=100)
    ctx = ToolContext(session=db_session, run_id=None, artifact_root=tmp_path)  # type: ignore[arg-type]
    res = group.execute(ctx, "dump", {})
    assert not res.is_error
    assert len(res.artifacts) == 1
    assert "<artifact sha256=" in res.text
    _, raw = artifacts.read_bytes(db_session, res.artifacts[0].sha256, root=tmp_path)
    assert b"row 99" in raw


def test_complete_tool_frozen_criteria_and_deterministic_check(db_session: Session, tmp_path: Path):
    criteria = ["SVG renders cleanly", "Under 200 paths"]
    tool = make_complete_tool(
        criteria=criteria,
        check=lambda payload: ["missing path_count"] if "path_count" not in payload else [],
    )
    group = ToolGroup([tool])
    ctx = ToolContext(session=db_session, run_id=1, artifact_root=tmp_path)

    assert group.execute(ctx, "Complete", {"status": "bad", "summary": "x"}).is_error
    assert group.execute(ctx, "Complete", {"status": "done", "summary": "   "}).is_error
    assert group.execute(ctx, "Complete", {"status": "done", "summary": "ok"}).is_error

    # Missing second criterion + empty evidence
    partial = group.execute(
        ctx,
        "Complete",
        {"status": "done", "summary": "ok", "criteria": [{"criterion": criteria[0], "status": "met", "evidence": ""}]},
    )
    assert partial.is_error
    assert "missing evidence" in partial.text
    assert "missing criterion" in partial.text

    # Not met criterion rejected
    not_met = group.execute(
        ctx,
        "Complete",
        {
            "status": "done",
            "summary": "ok",
            "criteria": [
                {"criterion": criteria[0], "status": "met", "evidence": "resvg ok"},
                {"criterion": criteria[1], "status": "not_met", "evidence": "250 paths"},
            ],
        },
    )
    assert not_met.is_error
    assert "not met" in not_met.text

    # Deterministic check rejects missing field
    check_fail = group.execute(
        ctx,
        "Complete",
        {
            "status": "done",
            "summary": "ok",
            "criteria": [
                {"criterion": criteria[0], "status": "met", "evidence": "resvg ok"},
                {"criterion": criteria[1], "status": "met", "evidence": "120 paths"},
            ],
        },
    )
    assert check_fail.is_error
    assert "missing path_count" in check_fail.text

    # Passing call ends the run
    ok = group.execute(
        ctx,
        "Complete",
        {
            "status": "done",
            "summary": "Reconstructed cleanly",
            "path_count": 120,
            "criteria": [
                {"criterion": criteria[0], "status": "met", "evidence": "resvg ok"},
                {"criterion": criteria[1], "status": "met", "evidence": "120 paths"},
            ],
        },
    )
    assert not ok.is_error
    assert ok.ending_status == "done"
    assert ok.ending_payload is not None
    assert ok.ending_payload["path_count"] == 120


def test_complete_tool_shows_frozen_criteria_verbatim():
    # The gate matches criteria by exact text, so the model has to be shown that text (trial run 2026-11-30: Haiku
    # invented its own criteria when they were hidden, and Complete(done) was refused).
    frozen = ["The SVG renders.", "IoU is at least 0.9."]
    spec = make_complete_tool(criteria=frozen)
    for c in frozen:
        assert c in spec.description
    assert spec.parameters["properties"]["criteria"]["items"]["properties"]["criterion"]["enum"] == frozen
    assert "criteria" not in make_complete_tool().parameters["properties"]
