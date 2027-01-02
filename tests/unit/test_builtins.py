import datetime
import io
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session

from strataagent import artifacts, builtins, cli, db, engine, llm, models, settings, store
from strataagent.tools import ToolContext, ToolGroup, ToolResult, ToolSpec, make_complete_tool


def _png_bytes(width: int = 32, height: int = 24, color: tuple[int, int, int] = (20, 40, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


class _RecordingLlm:
    """Scripted LLM that records every `messages` payload sent to `complete`."""

    def __init__(self, responses: list[llm.LlmResponse]) -> None:
        self._responses = list(responses)
        self.recorded_messages: list[list[dict[str, Any]]] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.recorded_messages.append(req.messages)
        return self._responses.pop(0)

    def submit_async(self, req: llm.LlmRequest) -> int:
        del req
        raise AssertionError("unexpected async call")

    def poll_async(self, job_id: int) -> llm.LlmResponse | None:
        del job_id
        raise AssertionError("unexpected poll call")


def test_parse_artifact_ref_variants():
    sha = "a" * 64
    p0 = artifacts.parse_artifact_ref(sha)
    assert p0.sha256 == sha
    assert not p0.has_selector

    p1 = artifacts.parse_artifact_ref(f"artifact://{sha}:10-25")
    assert p1.sha256 == sha
    assert p1.start_line == 10
    assert p1.end_line == 25
    assert p1.has_selector

    p2 = artifacts.parse_artifact_ref(f"artifact://{sha}:10-")
    assert p2.start_line == 10
    assert p2.end_line is None

    p3 = artifacts.parse_artifact_ref(f"artifact://{sha}:7")
    assert p3.start_line == 7
    assert p3.end_line == 7

    p4 = artifacts.parse_artifact_ref(f"artifact://{sha}:raw")
    assert p4.raw
    assert p4.has_selector

    for bad in ("", "not-a-sha", f"artifact://{sha}:0-5", f"artifact://{sha}:10-5", f"artifact://{sha}:nope"):
        with pytest.raises(ValueError, match=r"."):
            artifacts.parse_artifact_ref(bad)


def test_read_and_grep_over_spilled_artifact(db_session: Session, tmp_path: Path):
    run = engine.create_run(db_session, engine.RunSpec(template_name="t", initial_user_message="go"))
    big_text = "\n".join(f"line_{i:04d} payload value={i * 3}" for i in range(1, 201))

    def _noisy(_ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        return ToolResult(text=big_text)

    group = ToolGroup(
        [
            ToolSpec(
                name="noisy", description="big output", parameters={"type": "object", "properties": {}}, handler=_noisy
            ),
            builtins.make_read_tool(max_chars=500),
            builtins.make_grep_tool(),
        ],
        max_result_chars=500,
    )
    ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)

    spilled = group.execute(ctx, "noisy", {})
    assert len(spilled.artifacts) == 1
    sha = spilled.artifacts[0].sha256
    assert f"artifact://{sha}" in spilled.text
    assert 'lines="200"' in spilled.text
    assert "Call Read(" in spilled.text

    # Unranged read of oversized artifact returns stub idempotently without re-spilling (artifacts.md §4a).
    unranged = group.execute(ctx, "Read", {"ref": f"artifact://{sha}"})
    assert not unranged.is_error
    assert unranged.truncated
    assert len(unranged.artifacts) == 0
    assert "Call Read(" in unranged.text

    # Ranged read returns line-numbered lines and continuation footer.
    ranged = group.execute(ctx, "Read", {"ref": f"artifact://{sha}:10-15"})
    assert not ranged.is_error
    assert "10\tline_0010 payload value=30" in ranged.text
    assert "15\tline_0015 payload value=45" in ranged.text
    assert "16-200" in ranged.text

    # Grep jumps straight to matching lines with context.
    found = group.execute(ctx, "Grep", {"ref": f"artifact://{sha}", "pattern": "line_0150", "context_lines": 1})
    assert not found.is_error
    assert "149\tline_0149" in found.text
    assert "150\tline_0150" in found.text
    assert "151\tline_0151" in found.text

    # Non-matching grep and invalid regex.
    none = group.execute(ctx, "Grep", {"ref": f"artifact://{sha}", "pattern": "does_not_exist"})
    assert not none.is_error
    assert "No matches" in none.text
    bad_re = group.execute(ctx, "Grep", {"ref": f"artifact://{sha}", "pattern": "[unclosed"})
    assert bad_re.is_error

    # Reading an image artifact points the model to InspectImage.
    img_ref = artifacts.store_bytes(db_session, _png_bytes(), kind="img", media_type="image/png", root=tmp_path)
    img_read = group.execute(ctx, "Read", {"ref": f"artifact://{img_ref.sha256}"})
    assert img_read.is_error
    assert "InspectImage" in img_read.text

    # Reading a missing artifact, invalid ref, bad range, empty artifact, and beyond-EOF.
    missing = group.execute(ctx, "Read", {"ref": f"artifact://{'0' * 64}"})
    assert missing.is_error
    assert group.execute(ctx, "Read", {"ref": "not-a-ref"}).is_error
    assert group.execute(ctx, "Read", {"ref": f"artifact://{sha}", "start_line": 0}).is_error
    swapped = group.execute(ctx, "Read", {"ref": f"artifact://{sha}", "start_line": 20, "end_line": 10})
    assert not swapped.is_error
    assert "10\tline_" in swapped.text
    assert "21\tline_" not in swapped.text
    beyond = group.execute(ctx, "Read", {"ref": f"artifact://{sha}:999-1000"})
    assert not beyond.is_error
    assert "exceeds total lines" in beyond.text
    empty_ref = artifacts.store_text(db_session, "", kind="tool_output", root=tmp_path)
    empty_res = group.execute(ctx, "Read", {"ref": f"artifact://{empty_ref.sha256}"})
    assert not empty_res.is_error
    assert "Empty artifact" in empty_res.text

    # Grep error paths: empty pattern, bad ref, missing artifact, binary/image, truncated matches.
    assert group.execute(ctx, "Grep", {"ref": f"artifact://{sha}", "pattern": ""}).is_error
    assert group.execute(ctx, "Grep", {"ref": "bad-ref", "pattern": "x"}).is_error
    assert group.execute(ctx, "Grep", {"ref": f"artifact://{'0' * 64}", "pattern": "x"}).is_error
    assert group.execute(ctx, "Grep", {"ref": f"artifact://{img_ref.sha256}", "pattern": "x"}).is_error
    many = group.execute(ctx, "Grep", {"ref": f"artifact://{sha}", "pattern": "line_", "max_matches": 2})
    assert many.truncated
    assert "Showed first 2 of 200" in many.text

    # InspectImage error paths: bad op, bad ref, missing, non-image, bad region.
    inspect_group = ToolGroup([builtins.make_inspect_image_tool()])
    assert inspect_group.execute(ctx, "InspectImage", {"id": f"artifact://{img_ref.sha256}", "op": "ask"}).is_error
    assert inspect_group.execute(ctx, "InspectImage", {"id": "bad", "op": "view"}).is_error
    assert inspect_group.execute(ctx, "InspectImage", {"id": f"artifact://{'0' * 64}", "op": "view"}).is_error
    assert inspect_group.execute(ctx, "InspectImage", {"id": f"artifact://{sha}", "op": "view"}).is_error
    assert inspect_group.execute(ctx, "InspectImage", {"id": f"artifact://{img_ref.sha256}", "region": "nope"}).is_error
    assert inspect_group.execute(
        ctx, "InspectImage", {"id": f"artifact://{img_ref.sha256}", "region": {"x": 0}}
    ).is_error
    assert inspect_group.execute(
        ctx, "InspectImage", {"id": f"artifact://{img_ref.sha256}", "region": {"x": 0, "y": 0, "width": 0, "height": 5}}
    ).is_error

    # format_stub with image dimensions in meta (distinct bytes so content-addressed store creates a fresh row).
    dims_img = artifacts.store_bytes(
        db_session,
        _png_bytes(32, 24, (1, 2, 3)),
        kind="source",
        media_type="image/png",
        meta={"width": 32, "height": 24},
        root=tmp_path,
    )
    stub = artifacts.format_stub(dims_img, "")
    assert 'dims="32x24"' in stub
    assert "InspectImage" in stub

    # Long single-line artifact: normal Read marks truncated=True and :raw + char_offset paginates unclipped tail.
    long_line = "A" * 1200 + "TAIL_MARKER_XYZ"
    long_ref = artifacts.store_text(db_session, long_line, kind="tool_output", root=tmp_path)
    wide_read = ToolGroup([builtins.make_read_tool(max_chars=5000)])
    clipped_res = wide_read.execute(ctx, "Read", {"ref": f"artifact://{long_ref.sha256}:1-1"})
    assert clipped_res.truncated
    assert "clipped at 1000 chars" in clipped_res.text
    raw_head = group.execute(ctx, "Read", {"ref": f"artifact://{long_ref.sha256}:raw"})
    assert raw_head.truncated
    assert "char_offset=500" in raw_head.text
    raw_tail = group.execute(ctx, "Read", {"ref": f"artifact://{long_ref.sha256}:raw", "char_offset": 1000})
    assert not raw_tail.truncated
    assert "TAIL_MARKER_XYZ" in raw_tail.text
    assert group.execute(ctx, "Read", {"ref": f"artifact://{long_ref.sha256}:raw", "char_offset": -1}).is_error
    past_eof = group.execute(ctx, "Read", {"ref": f"artifact://{long_ref.sha256}:raw", "char_offset": 99_999})
    assert not past_eof.truncated
    assert "reaches or exceeds" in past_eof.text

    # Grep respects total max_chars cap even with no_spill=True.
    tight_grep = ToolGroup([builtins.make_grep_tool(max_chars=120)])
    capped = tight_grep.execute(ctx, "Grep", {"ref": f"artifact://{sha}", "pattern": "line_", "max_matches": 200})
    assert capped.truncated
    assert "Output capped at 120 chars" in capped.text
    assert len(capped.text) < 400


def test_inspect_image_file_paths_magic_sniff_and_downscale(db_session: Session, tmp_path: Path) -> None:
    """InspectImage accepts local raster file paths (sniffed by magic bytes), lenient regions, and downscales >max_dimension."""
    run = engine.create_run(db_session, engine.RunSpec(initial_user_message="inspect files"))
    db_session.commit()
    ctx = ToolContext(session=db_session, run_id=run.id, artifact_root=tmp_path)
    group = ToolGroup([builtins.make_inspect_image_tool(max_dimension=100, max_file_bytes=50_000)])

    # 1. Empty id -> error
    assert group.execute(ctx, "InspectImage", {"id": ""}).is_error

    # 2. Local JPEG bytes saved with .png extension -> sniffed as image/jpeg via magic bytes, ingested as artifact
    jpg_path = tmp_path / "mislabeled.png"
    buf = io.BytesIO()
    Image.new("RGB", (200, 100), (10, 20, 30)).save(buf, format="JPEG")
    jpg_path.write_bytes(buf.getvalue())
    res = group.execute(ctx, "InspectImage", {"path": str(jpg_path)})
    assert not res.is_error
    assert "downscaled to 100x50 (scale=0.50x)" in res.text
    assert len(res.image_refs) == 1
    assert any(a.media_type == "image/jpeg" for a in res.artifacts)

    # 3. Cropping a region on the same oversized file extracts from original full-res bytes (1:1, no downscale)
    crop = group.execute(ctx, "InspectImage", {"image": str(jpg_path), "region": [20, 10, 60, 40]})
    assert not crop.is_error
    assert "x=20, y=10, width=60, height=40" in crop.text
    assert "Downscaled crop" not in crop.text
    _, crop_bytes = artifacts.read_bytes(db_session, crop.image_refs[0], root=tmp_path)
    assert Image.open(io.BytesIO(crop_bytes)).size == (60, 40)

    # 4. Oversized crop (>max_dimension) is downscaled and announced; lenient {x, y, w, h} accepted
    big_crop = group.execute(ctx, "InspectImage", {"id": str(jpg_path), "region": {"x": 0, "y": 0, "w": 180, "h": 90}})
    assert not big_crop.is_error
    assert "Downscaled crop 180x90 -> 100x50" in big_crop.text
    assert group.execute(ctx, "InspectImage", {"id": str(jpg_path), "region": ["a", 0, 10, 10]}).is_error

    # 5. Non-image file (text/SVG), corrupt PNG bytes, oversized file, and missing file are rejected cleanly
    txt_path = tmp_path / "secret.txt"
    txt_path.write_text("not an image", encoding="utf-8")
    assert group.execute(ctx, "InspectImage", {"path": str(txt_path)}).is_error

    corrupt_png = tmp_path / "corrupt.png"
    corrupt_png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"garbage")
    assert group.execute(ctx, "InspectImage", {"path": str(corrupt_png)}).is_error

    huge_file = tmp_path / "huge.png"
    huge_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 60_000)
    assert group.execute(ctx, "InspectImage", {"path": str(huge_file)}).is_error

    # 6. Magic-byte sniffing for GIF and WebP
    assert builtins._sniff_raster_mime(b"GIF89a...") == "image/gif"
    assert builtins._sniff_raster_mime(b"RIFF\x00\x00\x00\x00WEBP...") == "image/webp"

    # 7. Oversized CMYK JPEG converts cleanly to RGB before PNG encoding (both whole-view downscale and crop)
    cmyk_path = tmp_path / "print_plate.jpg"
    cmyk_buf = io.BytesIO()
    Image.new("CMYK", (200, 120), (10, 20, 30, 40)).save(cmyk_buf, format="JPEG")
    cmyk_path.write_bytes(cmyk_buf.getvalue())
    cmyk_view = group.execute(ctx, "InspectImage", {"path": str(cmyk_path)})
    assert not cmyk_view.is_error
    assert "downscaled to 100x60 (scale=0.50x)" in cmyk_view.text
    cmyk_crop = group.execute(ctx, "InspectImage", {"path": str(cmyk_path), "region": [10, 10, 40, 40]})
    assert not cmyk_crop.is_error


def test_inspect_image_crop_and_one_turn_eviction(db_session: Session, tmp_path: Path):
    spec_img = artifacts.store_bytes(
        db_session, _png_bytes(40, 30, (255, 0, 0)), kind="source", media_type="image/png", root=tmp_path
    )
    extra_img = artifacts.store_bytes(
        db_session, _png_bytes(40, 30, (0, 255, 0)), kind="diff", media_type="image/png", root=tmp_path
    )

    run = engine.create_run(
        db_session,
        engine.RunSpec(
            template_name="vision_test",
            initial_user_message="Inspect the image.",
            initial_image_refs=[spec_img.sha256],
        ),
    )

    tools = ToolGroup([builtins.make_inspect_image_tool(), make_complete_tool()])
    client = _RecordingLlm(
        [
            # Turn 1: call InspectImage with a crop (ephemeral one-turn).
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(
                        id="tc1",
                        name="InspectImage",
                        arguments={
                            "id": f"artifact://{extra_img.sha256}",
                            "op": "view",
                            "region": {"x": 4, "y": 5, "width": 10, "height": 8},
                        },
                    )
                ]
            ),
            # Turn 2: call InspectImage with pin=True on extra_img (kept in later turns).
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(
                        id="tc2",
                        name="InspectImage",
                        arguments={"id": f"artifact://{extra_img.sha256}", "op": "view", "pin": True},
                    )
                ]
            ),
            # Turn 3: complete.
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(id="tc3", name="Complete", arguments={"status": "done", "summary": "Inspected."})
                ]
            ),
        ]
    )

    final = engine.drive_run(db_session, run.id, llm_client=client, tools=tools, artifact_root=tmp_path)
    assert final.status == "done"
    assert len(client.recorded_messages) == 3

    # Turn 2 saw the cropped image as an image_url block (immediately preceding turn).
    turn2_msgs = client.recorded_messages[1]
    assert isinstance(turn2_msgs[0]["content"], list)  # initial spec image is pinned
    assert isinstance(turn2_msgs[-1]["content"], list)  # one-turn crop is materialised on turn 2

    # Turn 3: the earlier one-turn crop was evicted to a text note, while initial spec + pinned image remain lists!
    turn3_msgs = client.recorded_messages[2]
    assert isinstance(turn3_msgs[0]["content"], list)  # initial spec image still pinned
    evicted_frames = [
        m for m in turn3_msgs if isinstance(m.get("content"), str) and "Evicted one-turn image" in m["content"]
    ]
    assert len(evicted_frames) == 1
    assert isinstance(turn3_msgs[-1]["content"], list)  # newly pinned image is materialised


def test_report_problem_validation_persistence_api_and_cli(client: TestClient, capsys: pytest.CaptureFixture[str]):
    group = ToolGroup([builtins.make_report_problem_tool()])
    with db.session() as s:
        run = engine.create_run(s, engine.RunSpec(template_name="arm_g", initial_user_message="vectorise"))
        run_id = run.id
        ctx = ToolContext(session=s, run_id=run_id)

        # Validation guards.
        assert group.execute(
            ctx,
            "ReportProblem",
            {
                "subject_kind": "nope",
                "subject_name": "x",
                "priority": "note",
                "problem": "p",
                "expected": "e",
                "evidence": "ev",
                "workaround": "w",
            },
        ).is_error
        assert group.execute(
            ctx,
            "ReportProblem",
            {
                "subject_kind": "tool",
                "subject_name": "",
                "priority": "note",
                "problem": "p",
                "expected": "e",
                "evidence": "ev",
                "workaround": "w",
            },
        ).is_error
        assert group.execute(
            ctx,
            "ReportProblem",
            {
                "subject_kind": "tool",
                "subject_name": "x",
                "priority": "urgent",
                "problem": "p",
                "expected": "e",
                "evidence": "ev",
                "workaround": "w",
            },
        ).is_error
        assert group.execute(
            ctx,
            "ReportProblem",
            {
                "subject_kind": "tool",
                "subject_name": "x",
                "priority": "note",
                "problem": "",
                "expected": "e",
                "evidence": "ev",
                "workaround": "w",
            },
        ).is_error

        # Anti-lazy-blocker guard: blocker must omit workaround; impairment must include workaround.
        bad_blocker = group.execute(
            ctx,
            "ReportProblem",
            {
                "subject_kind": "tool",
                "subject_name": "propose_reconstructions",
                "priority": "blocker",
                "problem": "Only fits one primitive per region",
                "expected": "Split touching strokes first",
                "workaround": "Fell back to vtracer",
                "evidence": "local_iou=0.12",
            },
        )
        assert bad_blocker.is_error
        assert "impairment" in bad_blocker.text

        bad_impairment = group.execute(
            ctx,
            "ReportProblem",
            {
                "subject_kind": "tool",
                "subject_name": "propose_reconstructions",
                "priority": "impairment",
                "problem": "Only fits one primitive per region",
                "expected": "Split touching strokes first",
                "evidence": "local_iou=0.12",
            },
        )
        assert bad_impairment.is_error
        assert "workaround" in bad_impairment.text

        # Valid impairment report persists and instructs model to continue.
        ok_imp = group.execute(
            ctx,
            "ReportProblem",
            {
                "subject_kind": "capability",
                "subject_name": "stroke_splitting",
                "priority": "impairment",
                "problem": "Touching strokes form one connected component.",
                "expected": "A tool to split junctions before fitting.",
                "workaround": "Kept contour fallback.",
                "evidence": "region r_001 local_iou=0.12",
            },
        )
        assert not ok_imp.is_error
        assert "Continue with the task" in ok_imp.text

        # Valid blocker report (no workaround).
        ok_blk = group.execute(
            ctx,
            "ReportProblem",
            {
                "subject_kind": "harness",
                "subject_name": "potrace_fallback",
                "priority": "blocker",
                "problem": "Potrace is not offered as a fallback candidate.",
                "expected": "Offer potrace alongside vtracer.",
                "evidence": "Only vtracer in propose_reconstructions",
            },
        )
        assert not ok_blk.is_error

    # API list + filter + triage PATCH.
    r = client.get("/api/problems")
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) == 2
    assert rows[0]["priority"] == "blocker"
    assert rows[0]["workaround"] is None
    assert rows[1]["priority"] == "impairment"
    assert rows[1]["workaround"] == "Kept contour fallback."

    pid = rows[0]["id"]
    p = client.patch(f"/api/problems/{pid}", json={"status": "resolved"})
    assert p.status_code == 200
    assert p.json()["status"] == "resolved"

    assert (
        len(client.get("/api/problems", params={"status": "open", "run_id": run_id, "priority": "impairment"}).json())
        == 1
    )
    assert client.patch("/api/problems/9999", json={"status": "triaged"}).status_code == 404

    # Cursor pagination via /api/problems/page and /api/problems?after=...&limit=...
    page1 = client.get("/api/problems/page", params={"limit": 1}).json()
    assert len(page1["items"]) == 1
    assert page1["next"] == str(page1["items"][0]["id"])
    page2 = client.get("/api/problems/page", params={"limit": 1, "after": int(page1["next"])}).json()
    assert len(page2["items"]) == 1
    assert page2["next"] is None

    # CLI listing.
    assert cli.main(["problems", "--json"]) == 0
    cli_rows = json.loads(capsys.readouterr().out)
    assert len(cli_rows) == 2
    assert cli.main(["problems", "--status", "open"]) == 0
    assert "stroke_splitting" in capsys.readouterr().out

    # Deleting the run detaches problem reports rather than failing FK constraints.
    with db.session() as s:
        store.delete_run(s, run_id)
        remaining = store.list_problems(s)
        assert len(remaining) == 2
        assert all(item.run_id is None for item in remaining)


def test_unread_tracks_failed_read_only_tools_on_outcome(db_session: Session, tmp_path: Path):
    run = engine.create_run(db_session, engine.RunSpec(template_name="unread_test", initial_user_message="read"))
    tools = ToolGroup([builtins.make_read_tool(), make_complete_tool()])
    client = _RecordingLlm(
        [
            llm.LlmResponse(
                tool_calls=[llm.LlmToolCall(id="tc1", name="Read", arguments={"ref": f"artifact://{'f' * 64}"})]
            ),
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(id="tc2", name="Complete", arguments={"status": "done", "summary": "Done anyway."})
                ]
            ),
        ]
    )
    final = engine.drive_run(db_session, run.id, llm_client=client, tools=tools, artifact_root=tmp_path)
    assert final.status == "done"
    assert final.outcome_json is not None
    outcome = json.loads(final.outcome_json)
    assert len(outcome["unread"]) == 1
    assert outcome["unread"][0]["tool"] == "Read"
    digest = outcome["digest"]
    assert digest["tool_calls"] == 2
    assert digest["tool_errors"] == 1
    assert digest["unread_count"] == 1
    assert digest["high_friction"] is True
    assert digest["max_tool_result_chars"] > 0


def test_retrospect_validation_persistence_api_cli_and_final_turn(
    client: TestClient, capsys: pytest.CaptureFixture[str]
):
    group = ToolGroup([*builtins.keel_builtin_tools(), make_complete_tool()])
    # Final-turn steer advertises Complete, ReportProblem, and Retrospect (not Read/Grep/InspectImage).
    final_names = {s["function"]["name"] for s in group.advertised_schemas(endings_only=True)}
    assert final_names == {"Complete", "ReportProblem", "Retrospect"}

    with db.session() as s:
        run = engine.create_run(s, engine.RunSpec(template_name="arm_g", initial_user_message="vectorise"))
        run_id = run.id
        ctx = ToolContext(session=s, run_id=run_id)

        # Validation guards.
        base: dict[str, Any] = {
            "category": "procedure",
            "subject_kind": "tool",
            "subject_name": "detect_hatching",
            "observation": "hatch_patch has 21 parallel lines at 51.4 deg.",
            "implication": "Call detect_hatching before split_region on engraving regions.",
            "evidence": "detect_hatching(r_001) spacing_cv=0.011",
            "confidence": "observed_once",
        }
        assert group.execute(ctx, "Retrospect", {**base, "category": "bogus"}).is_error
        assert group.execute(ctx, "Retrospect", {**base, "subject_kind": "bogus"}).is_error
        assert group.execute(ctx, "Retrospect", {**base, "subject_name": ""}).is_error
        assert group.execute(ctx, "Retrospect", {**base, "evidence": ""}).is_error
        assert group.execute(ctx, "Retrospect", {**base, "confidence": "guess"}).is_error

        # Valid call works even under endings_only=True (final-turn steer).
        res = group.execute(ctx, "Retrospect", base, endings_only=True)
        assert not res.is_error
        assert "Recorded learning candidate #" in res.text

        # Second learning for pagination check.
        res2 = group.execute(
            ctx, "Retrospect", {**base, "category": "success_shield", "confidence": "observed_repeatedly"}
        )
        assert not res2.is_error

        digest = engine.compute_run_digest(s, run_id)
        assert digest.learnings_captured == 2

    # API list, filter, cursor pagination, and PATCH status.
    rows = client.get("/api/learnings").json()
    assert len(rows) == 2
    assert (
        len(
            client.get(
                "/api/learnings", params={"run_id": run_id, "category": "procedure", "status": "candidate"}
            ).json()
        )
        == 1
    )
    p1 = client.get("/api/learnings/page", params={"limit": 1}).json()
    assert len(p1["items"]) == 1
    assert p1["next"] == str(p1["items"][0]["id"])
    p2 = client.get("/api/learnings/page", params={"limit": 1, "after": int(p1["next"])}).json()
    assert len(p2["items"]) == 1
    assert p2["next"] is None

    lid = rows[0]["id"]
    upd = client.patch(f"/api/learnings/{lid}", json={"status": "promoted"})
    assert upd.status_code == 200
    assert upd.json()["status"] == "promoted"
    assert client.patch("/api/learnings/9999", json={"status": "rejected"}).status_code == 404

    # CLI listing.
    assert cli.main(["learnings", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 2
    assert cli.main(["learnings", "--status", "promoted"]) == 0
    assert "detect_hatching" in capsys.readouterr().out

    # Deleting the run detaches learning candidates cleanly.
    with db.session() as s:
        store.delete_run(s, run_id)
        remaining = store.list_learnings(s)
        assert len(remaining) == 2
        assert all(item.run_id is None for item in remaining)


def test_budget_exhausted_is_distinct_terminal_status(db_session: Session):
    run = engine.create_run(
        db_session,
        engine.RunSpec(
            template_name="budget_test",
            initial_user_message="go",
            budgets=engine.RunBudgets(max_turns=1),
        ),
    )
    tools = ToolGroup([builtins.make_read_tool(), make_complete_tool()])
    client = _RecordingLlm(
        [
            llm.LlmResponse(
                tool_calls=[llm.LlmToolCall(id="tc1", name="Read", arguments={"ref": f"artifact://{'0' * 64}"})]
            ),
            # Final-turn steer fires; model tries a non-ending tool again -> terminates as budget_exhausted (not failed).
            llm.LlmResponse(
                tool_calls=[llm.LlmToolCall(id="tc2", name="Read", arguments={"ref": f"artifact://{'0' * 64}"})]
            ),
        ]
    )
    final = engine.drive_run(db_session, run.id, llm_client=client, tools=tools)
    assert final.status == "budget_exhausted"
    assert final.outcome_json is not None
    outcome = json.loads(final.outcome_json)
    assert outcome["error"] == "budget_exhausted"
    assert outcome["digest"]["high_friction"] is True


def test_final_turn_retrospect_preserves_completion_turn(db_session: Session):
    run = engine.create_run(
        db_session,
        engine.RunSpec(
            template_name="retrospect_final_turn",
            initial_user_message="go",
            budgets=engine.RunBudgets(max_turns=1),
        ),
    )
    tools = ToolGroup([*builtins.keel_builtin_tools(), make_complete_tool()])
    advertised_per_turn: list[list[str]] = []

    class _SchemaCapturingLlm(llm.LlmClient):
        def __init__(self, responses: list[llm.LlmResponse]) -> None:
            self._responses = list(responses)

        def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
            advertised_per_turn.append(sorted(t["function"]["name"] for t in req.tools))
            return self._responses.pop(0)

    client = _SchemaCapturingLlm(
        [
            # Turn 1: hits max_turns=1.
            llm.LlmResponse(
                tool_calls=[llm.LlmToolCall(id="tc1", name="Read", arguments={"ref": f"artifact://{'0' * 64}"})]
            ),
            # Turn 2 (budget-steered final turn): calls Retrospect + Complete together; Retrospect succeeds,
            # Complete hits terminal_not_exclusive, and engine reserves one completion-only turn.
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(
                        id="tc2",
                        name="Retrospect",
                        arguments={
                            "category": "procedure",
                            "subject_kind": "tool",
                            "subject_name": "detect_hatching",
                            "observation": "Running detect_hatching before proposing avoids wasted turns.",
                            "implication": "Always run detect_hatching first on dense parallel strokes.",
                            "evidence": "Single run on hatch_patch",
                            "confidence": "observed_once",
                        },
                    ),
                    llm.LlmToolCall(id="tc3", name="Complete", arguments={"status": "done", "summary": "Too early"}),
                ]
            ),
            # Turn 3 (completion-only follow-up): only Complete is advertised; model completes cleanly.
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(
                        id="tc4",
                        name="Complete",
                        arguments={"status": "done", "summary": "Finished cleanly after retrospect."},
                    )
                ]
            ),
        ]
    )

    final = engine.drive_run(db_session, run.id, llm_client=client, tools=tools)
    assert final.status == "done"
    assert final.outcome_json is not None
    outcome = json.loads(final.outcome_json)
    assert outcome["summary"] == "Finished cleanly after retrospect."
    assert outcome["digest"]["learnings_captured"] == 1
    # Advertised tool schemas stay byte-identical across all turns so Anthropic's prompt cache never busts;
    # final-turn permissions (`endings_only` / `allow_final_turn_bookkeeping`) are enforced at execution time.
    assert advertised_per_turn[0] == advertised_per_turn[1] == advertised_per_turn[2]


def test_promoted_learning_injection_and_digest_calibration(db_session: Session):
    # Seed 3 learnings for template 'arm_g': 1 promoted, 1 candidate, 1 rejected, plus 1 promoted for another template.
    now = datetime.datetime.now(datetime.UTC)
    db_session.add_all(
        [
            models.LearningCandidate(
                run_id=None,
                template_name="arm_g",
                category="procedure",
                subject_kind="tool",
                subject_name="detect_hatching",
                observation="Hatch fitter misses rounded corners.",
                implication="Compare against Potrace when corners are rounded.",
                evidence="hatch_patch",
                confidence="observed_once",
                status="promoted",
                created=now,
            ),
            models.LearningCandidate(
                run_id=None,
                template_name="arm_g",
                category="procedure",
                subject_kind="tool",
                subject_name="split_region",
                observation="Unreviewed candidate.",
                implication="Should not be injected.",
                evidence="x",
                confidence="observed_once",
                status="candidate",
                created=now,
            ),
            models.LearningCandidate(
                run_id=None,
                template_name="arm_g",
                category="procedure",
                subject_kind="tool",
                subject_name="rollback",
                observation="Rejected candidate.",
                implication="Should not be injected.",
                evidence="x",
                confidence="observed_once",
                status="rejected",
                created=now,
            ),
            models.LearningCandidate(
                run_id=None,
                template_name="other_template",
                category="repo_fact",
                subject_kind="harness",
                subject_name="other",
                observation="Other template learning.",
                implication="Not for arm_g.",
                evidence="x",
                confidence="observed_once",
                status="promoted",
                created=now,
            ),
        ]
    )
    db_session.commit()

    run = engine.create_run(
        db_session,
        engine.RunSpec(
            template_name="arm_g",
            system_prompt="Base prompt.",
            initial_user_message="go",
            inject_promoted_learnings=True,
        ),
    )
    frozen_spec = engine.RunSpec.model_validate_json(run.spec_json)
    assert frozen_spec.system_prompt == "Base prompt."
    effective_prompt = json.loads(run.state_json)["effective_system_prompt"]
    assert "Promoted Learnings" in effective_prompt
    assert "Hatch fitter misses rounded corners." in effective_prompt
    assert "Unreviewed candidate." not in effective_prompt
    assert "Rejected candidate." not in effective_prompt
    assert "Other template learning." not in effective_prompt

    # Isolated child refreshes learnings once without duplicating them; forked child keeps the exact parent snapshot.
    isolated = engine.spawn_subagent(db_session, run.id, "subtask", mode="isolated")
    iso_prompt = json.loads(isolated.state_json)["effective_system_prompt"]
    assert iso_prompt.count("Promoted Learnings") == 1
    assert iso_prompt.count("Hatch fitter misses rounded corners.") == 1

    # Reject the promoted learning: forked child still inherits parent's cached snapshot; new isolated child drops it.
    promoted_row = db_session.query(models.LearningCandidate).filter_by(status="promoted", template_name="arm_g").one()
    store.update_learning_status(db_session, promoted_row.id, "rejected")

    forked = engine.spawn_subagent(db_session, run.id, "forked subtask", mode="fork")
    assert json.loads(forked.state_json)["effective_system_prompt"] == effective_prompt

    isolated_after_reject = engine.spawn_subagent(db_session, run.id, "fresh subtask", mode="isolated")
    assert json.loads(isolated_after_reject.state_json)["effective_system_prompt"] == "Base prompt."

    # Single exploratory rollback is not high_friction; two rollbacks is high_friction.
    db_session.add(
        models.RunEvent(
            run_id=run.id,
            seq=10,
            kind="tool_call",
            payload_json=json.dumps({"id": "r1", "name": "rollback", "arguments": {"version": 1}}),
            created=now,
        )
    )
    db_session.commit()
    d1 = engine.compute_run_digest(db_session, run.id)
    assert d1.rollbacks == 1
    assert d1.high_friction is False

    db_session.add(
        models.RunEvent(
            run_id=run.id,
            seq=11,
            kind="tool_call",
            payload_json=json.dumps({"id": "r2", "name": "rollback", "arguments": {"version": 1}}),
            created=now,
        )
    )
    db_session.commit()
    d2 = engine.compute_run_digest(db_session, run.id)
    assert d2.rollbacks == 2
    assert d2.high_friction is True


def _report(text: str) -> dict[str, Any]:
    head, body, tail = text.split("\n")
    nonce = head.split('nonce="')[1].split('"')[0]
    assert head.startswith("<subagent_report ")
    assert tail == f'</subagent_report nonce="{nonce}">'
    return {**json.loads(body), "trust": head.split('trust="')[1].split('"')[0]}


def test_spawn_subagent_isolated_fork_and_depth_guard(db_session: Session):
    child_llm = _RecordingLlm(
        [
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(id="c1", name="Complete", arguments={"status": "done", "summary": "Isolated ok."})
                ]
            ),
            llm.LlmResponse(
                tool_calls=[
                    llm.LlmToolCall(id="c2", name="Complete", arguments={"status": "done", "summary": "Forked ok."})
                ]
            ),
        ]
    )
    parent = engine.create_run(
        db_session,
        engine.RunSpec(
            template_name="parent",
            system_prompt="Parent sys.",
            initial_user_message="start",
            priority="normal",
            budgets=engine.RunBudgets(max_turns=2),
        ),
    )
    spawn_tool = builtins.make_spawn_subagent_tool(llm_client=child_llm, max_depth=1, default_max_turns=6)
    group = ToolGroup([spawn_tool])
    ctx = ToolContext(session=db_session, run_id=parent.id)

    # Validation guards.
    assert group.execute(ctx, "SpawnSubagent", {"task": ""}).is_error
    assert group.execute(ctx, "SpawnSubagent", {"task": "work", "mode": "bad"}).is_error
    assert group.execute(ctx, "SpawnSubagent", {"task": "work", "max_turns": "nope"}).is_error

    # Isolated child runs synchronously (even though parent has priority="normal") and caps default turns to parent's 2.
    r1 = group.execute(ctx, "SpawnSubagent", {"task": "check region r_001", "mode": "isolated"})
    assert not r1.is_error
    p1 = _report(r1.text)
    assert p1["trust"] == "generated"  # isolated, and it called nothing but its ending
    assert p1["mode"] == "isolated"
    assert p1["status"] == "done"
    assert p1["outcome"]["summary"] == "Isolated ok."
    child1 = db_session.get(models.AgentRun, p1["child_run_id"])
    assert child1 is not None
    assert child1.priority == "high"
    assert engine.RunSpec.model_validate_json(child1.spec_json).budgets.max_turns == 2

    # Forked child inherits parent's conversation prefix.
    r2 = group.execute(ctx, "SpawnSubagent", {"task": "verify corners", "mode": "fork"})
    assert not r2.is_error
    p2 = _report(r2.text)
    assert p2["trust"] == "untrusted"  # a fork read whatever its parent had
    assert p2["mode"] == "fork"
    assert p2["status"] == "done"

    # Depth guard rejects spawning from inside a child run when max_depth=1.
    child_ctx = ToolContext(session=db_session, run_id=p1["child_run_id"])
    r_deep = group.execute(child_ctx, "SpawnSubagent", {"task": "nested"})
    assert r_deep.is_error
    assert "depth limit" in r_deep.text

    # RunDigest counts spawned subagents and store.list_child_runs / API expose them.
    digest = engine.compute_run_digest(db_session, parent.id)
    assert digest.subagents_spawned == 2
    children = store.list_child_runs(db_session, parent.id)
    assert [c.id for c in children] == [p1["child_run_id"], p2["child_run_id"]]
    with pytest.raises(KeyError, match="no run 999999"):
        store.list_child_runs(db_session, 999999)


def test_run_children_api_route(client: TestClient):
    with db.session() as s:
        parent = engine.create_run(s, engine.RunSpec(template_name="parent", initial_user_message="go"))
        child = engine.spawn_subagent(s, parent.id, "subtask", mode="isolated")
        parent_id, child_id = parent.id, child.id

    res = client.get(f"/api/runs/{parent_id}/children")
    assert res.status_code == 200
    rows = res.json()
    assert len(rows) == 1
    assert rows[0]["id"] == child_id
    assert rows[0]["parent_run_id"] == parent_id
    assert client.get("/api/runs/999999/children").status_code == 404


def test_a_sub_agent_handed_images_has_read_something(db_session: Session, tmp_path: Path):
    done = llm.LlmToolCall(id="c1", name="Complete", arguments={"status": "done", "summary": "Seen."})
    spawn = builtins.make_spawn_subagent_tool(llm_client=_RecordingLlm([llm.LlmResponse(tool_calls=[done])]))
    picture = artifacts.store_bytes(db_session, b"SRC", kind="image", media_type="image/png", root=tmp_path)
    spec = engine.RunSpec(initial_user_message="start", initial_image_refs=[picture.sha256], priority="normal")
    parent = engine.create_run(db_session, spec)
    ctx = ToolContext(session=db_session, run_id=parent.id, artifact_root=tmp_path)
    result = ToolGroup([spawn]).execute(ctx, "SpawnSubagent", {"task": "look"})
    assert _report(result.text)["trust"] == "untrusted"


def test_a_cache_retention_must_be_a_number_the_engine_can_read():
    with pytest.raises(ValueError, match="pattern=seconds"):
        settings._retention("claude-*=²")  # pyright: ignore[reportPrivateUsage]
