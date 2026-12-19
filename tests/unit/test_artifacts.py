from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from strataagent import artifacts


def test_store_and_read_bytes_is_content_addressed_and_idempotent(db_session: Session, tmp_path: Path):
    ref1 = artifacts.store_bytes(
        db_session, b"\x89PNG\r\n\x1a\nfake", kind="image", media_type="image/png", meta={"w": 10}, root=tmp_path
    )
    ref2 = artifacts.store_bytes(
        db_session, b"\x89PNG\r\n\x1a\nfake", kind="image", media_type="image/png", meta={"w": 99}, root=tmp_path
    )
    assert ref1.sha256 == ref2.sha256
    assert ref1.size_bytes == 12
    assert artifacts.get_meta(db_session, ref1.sha256).meta == {"w": 10}

    loaded_ref, data = artifacts.read_bytes(db_session, ref1.sha256, root=tmp_path)
    assert loaded_ref.sha256 == ref1.sha256
    assert data == b"\x89PNG\r\n\x1a\nfake"


def test_store_text_default_root_and_missing_errors(db_session: Session, tmp_path: Path):
    ref = artifacts.store_text(db_session, "hello world")
    loaded_ref, raw = artifacts.read_bytes(db_session, ref.sha256)
    assert loaded_ref.media_type == "text/plain; charset=utf-8"
    assert raw == b"hello world"

    with pytest.raises(KeyError, match="no artifact"):
        artifacts.get_meta(db_session, "0" * 64)
    with pytest.raises(KeyError, match="no artifact"):
        artifacts.read_bytes(db_session, "0" * 64)
    # Present in DB, missing on disk (e.g. different root)
    with pytest.raises(KeyError, match="missing on disk"):
        artifacts.read_bytes(db_session, ref.sha256, root=tmp_path)


def test_preview_text_and_format_stub(db_session: Session, tmp_path: Path):
    short = "line1\nline2"
    assert artifacts.preview_text(short) == "line1\nline2"

    long_lines = [f"L{i:02d}:" + ("x" * 20) for i in range(20)]
    preview = artifacts.preview_text("\n".join(long_lines), head_lines=2, tail_lines=2, max_line_chars=10)
    assert "L00:xxxxxx…[+14 chars]" in preview
    assert "... (16 lines omitted) ..." in preview
    assert "L19:xxxxxx…[+14 chars]" in preview

    ref = artifacts.store_text(db_session, "abc", root=tmp_path)
    stub = artifacts.format_stub(ref, "abc")
    assert f'sha256="{ref.sha256}"' in stub
    assert 'kind="tool_output"' in stub
    assert "</artifact>" in stub


def test_a_refused_artifact_ref_says_other_tools_are_called_by_name():
    for bad in ("", "x", "artifact://nothing"):
        with pytest.raises(ValueError, match="called by their own name"):
            artifacts.parse_artifact_ref(bad)
