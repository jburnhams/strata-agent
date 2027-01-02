"""Briefs that need a file: uploaded, referenced, located for the kind, and refused as a path."""

import datetime
import io
import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from strataagent import artifacts, cli, db, engine, service
from strataagent.authoring import inputs, runner, submit
from strataagent.authoring.kinds.redraw import REDRAW
from strataagent.models import VectorItem

MODELS = {"author": "m", "judge": "m", "sanity": "m", "review": "m", "solver": "m", "blind": "m"}


def png(size: tuple[int, int] = (20, 10), fmt: str = "PNG") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (200, 10, 10)).save(out, fmt)
    return out.getvalue()


def test_upload_takes_pictures_by_their_bytes(client: Any) -> None:
    r = client.post("/api/artifacts", content=png(fmt="JPEG"), headers={"Content-Type": "image/png"})
    assert r.status_code == 200, r.text
    assert r.json()["media_type"] == "image/jpeg"
    assert r.json()["kind"] == "upload"
    assert client.get(f"/api/artifacts/{r.json()['sha256']}/raw").content == png(fmt="JPEG")
    for bad in (b"<html></html>", png(fmt="BMP")):
        r = client.post("/api/artifacts", content=bad, headers={"Content-Type": "image/png"})
        assert r.status_code == 400, r.text


def test_upload_has_a_size_limit(db_session: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(inputs, "MAX_UPLOAD_BYTES", 10)
    with pytest.raises(ValueError, match="over"):
        inputs.store_upload(db_session, png(), root=tmp_path)


def test_a_queued_redraw_reads_the_uploaded_picture(client: Any) -> None:
    sha = client.post("/api/artifacts", content=png(), headers={"Content-Type": "image/png"}).json()["sha256"]
    brief = {"image": f"artifact://{sha}", "brief": "a red block", "_files": {"image": "/etc/hostname"}}
    r = client.post("/api/authoring", json={"kind": "redraw", "brief": brief, "models": {"author": "m", "judge": "j"}})
    assert r.status_code == 200, r.text
    with db.session() as s:
        run = s.get(engine.AgentRun, r.json()["id"])
        spec = engine.RunSpec.model_validate_json(run.spec_json)
        kept = spec.context["brief"]
        # the caller's `_files` is dropped, and the engine's own names the stored upload
        assert kept["_files"]["image"] == str(artifacts.artifact_path(s, sha))
        assert spec.initial_image_refs
        assert '"size": "20x10"' in spec.initial_user_message
        assert "artifact://" not in spec.initial_user_message.split("Brief:")[1].split("You have")[0]
        assert runner.rebuild_session(run, spec, s).brief["_files"] == kept["_files"]


@pytest.mark.parametrize(
    ("image", "said"),
    [
        ("/home/ada/x.png", "names no path"),
        (None, "names no path"),
        ("artifact://" + "0" * 64, "0000"),
        ("artifact://{sha}:1-2", "selector"),
    ],
)
def test_the_service_refuses_a_path_or_a_missing_artifact(client: Any, image: str | None, said: str) -> None:
    sha = client.post("/api/artifacts", content=png(), headers={"Content-Type": "image/png"}).json()["sha256"]
    brief = {} if image is None else {"image": image.format(sha=sha)}
    r = client.post("/api/authoring", json={"kind": "redraw", "brief": brief, "models": {"author": "m", "judge": "j"}})
    assert r.status_code in (400, 404)
    assert said in r.text


def test_the_command_line_uploads_the_files_a_brief_names(tmp_path: Path) -> None:
    picture = tmp_path / "p.png"
    picture.write_bytes(png())
    sent: list[tuple[int, str]] = []

    def upload(data: bytes, media_type: str) -> str:
        sent.append((len(data), media_type))
        return "a" * 64

    out = inputs.upload_named_files(REDRAW, {"image": str(picture), "brief": "x"}, upload)
    assert out == {"image": "artifact://" + "a" * 64, "brief": "x"}
    assert sent == [(len(png()), "image/png")]
    assert inputs.upload_named_files(REDRAW, out, upload) == out
    assert len(sent) == 1
    with pytest.raises(ValueError, match="no such file"):
        inputs.upload_named_files(REDRAW, {"image": str(tmp_path / "gone.png")}, upload)


def test_only_drafting_kinds_need_a_flashtap_server(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLASHTAP_URL", raising=False)
    assert [k for k in ("round_template", "story", "lesson") if submit.kind_named(k).drafts] == [
        "round_template",
        "story",
        "lesson",
    ]
    sha = client.post("/api/artifacts", content=png(), headers={"Content-Type": "image/png"}).json()["sha256"]
    r = client.post(
        "/api/authoring",
        json={"kind": "redraw", "brief": {"image": f"artifact://{sha}"}, "models": {"author": "m", "judge": "j"}},
    )
    assert r.status_code == 200, json.dumps(r.json())

    r = client.post("/api/authoring", json={"kind": "story", "brief": {}, "models": MODELS})
    assert r.status_code == 400, r.text
    assert "FLASHTAP_URL" in r.text


# Kinds an empty checkout can queue for real, with the least brief each takes. The others need something a test run does
# not have (a Flashtap checkout, a model kit, a vectorisation item, a spec file), so their queue step is stood in for.
_DIAGRAM = {"title": "a barn", "requirements": ["a red barn"]}
REAL_BRIEFS: dict[str, dict[str, Any]] = {
    **{f"diagram_{n}": _DIAGRAM for n in ("checked", "checked_library", "shapes", "solo", "solo_library", "svg")},
    "lesson": {},
    "story": {},
}


def test_every_registered_kind_is_taken_over_http(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 2.2's test: the route takes each kind. Only a kind with files refuses a brief for want of one."""
    submit.kind_named("story")  # registers them
    for name, brief in REAL_BRIEFS.items():
        r = client.post("/api/authoring", json={"kind": name, "brief": brief, "draft": False, "models": MODELS})
        assert r.status_code == 200, (name, r.text)
        assert r.json()["status"] == "queued"
    summary = r.json()
    queued: list[str] = []

    class Run:
        id = summary["id"]

    def queue(_s: Any, kind: Any, _brief: dict[str, Any], **_kw: Any) -> tuple[Any, None]:
        queued.append(kind.name)
        return Run(), None

    monkeypatch.setattr(submit.runner, "queue_authoring", queue)
    rest = sorted(set(submit.KINDS) - set(REAL_BRIEFS))
    for name in rest:
        r = client.post("/api/authoring", json={"kind": name, "brief": {}, "draft": False, "models": MODELS})
        if submit.KINDS[name].file_fields:
            assert r.status_code == 400, (name, r.text)
            assert "artifact://" in r.text
        else:
            assert r.status_code == 200, (name, r.text)
    assert queued == [n for n in rest if not submit.KINDS[n].file_fields]
    r = client.post("/api/authoring", json={"kind": "sculpture", "brief": {}})
    assert r.status_code == 400
    assert "No such kind" in r.text


def test_upload_refuses_other_content_types_and_an_over_long_body(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    assert client.post("/api/artifacts", content=png(), headers={"Content-Type": "text/plain"}).status_code == 415
    monkeypatch.setattr(inputs, "MAX_UPLOAD_BYTES", 10)
    r = client.post("/api/artifacts", content=png(), headers={"Content-Type": "image/png"})
    assert r.status_code == 413, r.text


def test_author_goes_through_the_same_intake(
    tmp_path: Path, db_env: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: dict[str, Any] = {}

    def run(_s: Any, _kind: Any, brief: dict[str, Any], **_kw: Any) -> Any:
        seen.update(brief)
        raise ValueError("stop here")

    monkeypatch.setattr(runner, "run_authoring", run)
    picture = tmp_path / "p.png"
    picture.write_bytes(png())
    brief = tmp_path / "brief.json"
    brief.write_text(json.dumps({"image": str(picture), "_files": {"image": "/etc/hostname"}}), encoding="utf-8")
    with pytest.raises(SystemExit, match="stop here"):
        cli.main(["author", "redraw", str(brief), "--flashtap-url", "http://flashtap.test"])
    assert seen["image"].startswith("artifact://")
    assert "_files" not in seen
    assert seen["_flashtap_url"] == "http://flashtap.test"
    with pytest.raises(SystemExit, match="No such kind"):
        cli.main(["author", "sculpture", str(brief)])


def test_submit_uploads_before_it_posts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, Any, str]] = []

    def call(url: str, body: Any = None, *, content_type: str = "") -> dict[str, Any]:
        calls.append((url, body, content_type))
        return {"sha256": "b" * 64, "id": 1, "status": "queued", "model": "m"}

    monkeypatch.setattr(service, "call", call)
    picture = tmp_path / "p.png"
    picture.write_bytes(png())
    brief = tmp_path / "brief.json"
    brief.write_text(json.dumps({"image": str(picture)}), encoding="utf-8")
    assert cli.main(["submit", "redraw", str(brief), "--url", "http://svc", "--code-mode", "off"]) == 0
    assert calls[0] == ("http://svc/api/artifacts", png(), "image/png")
    assert calls[1][1]["brief"] == {"image": "artifact://" + "b" * 64}
    assert calls[1][1]["code_mode"] == "off"
    brief.write_text(json.dumps({"image": str(tmp_path / "gone.png")}), encoding="utf-8")
    with pytest.raises(SystemExit, match="no such file"):
        cli.main(["submit", "redraw", str(brief), "--url", "http://svc"])


def test_the_command_line_says_a_picture_is_too_big_before_sending_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(inputs, "MAX_UPLOAD_BYTES", 10)
    picture = tmp_path / "p.png"
    picture.write_bytes(png())
    with pytest.raises(ValueError, match="is over"):
        inputs.upload_named_files(REDRAW, {"image": str(picture)}, lambda _d, _t: pytest.fail("sent"))


@pytest.mark.parametrize("name", ["vectorise_svg", "vectorise_scene"])
def test_a_queued_vectorisation_is_shown_its_source(client: Any, name: str) -> None:
    sha = client.post("/api/artifacts", content=png(), headers={"Content-Type": "image/png"}).json()["sha256"]
    with db.session() as s:
        item = VectorItem(
            name="block",
            stratum="synthetic",
            description="a red block",
            source_sha256=sha,
            ground_truth_svg_sha256=None,
            width=20,
            height=10,
            meta_json="{}",
            created=datetime.datetime.now(datetime.UTC),
        )
        s.add(item)
        s.commit()
        item_id = item.id
    r = client.post("/api/authoring", json={"kind": name, "brief": {"item_id": item_id}, "models": MODELS})
    assert r.status_code == 200, r.text
    with db.session() as s:
        run = s.get_one(engine.AgentRun, r.json()["id"])
        spec = engine.RunSpec.model_validate_json(run.spec_json)
        assert spec.initial_image_refs == [sha]
        assert f"artifact://{sha}" in spec.initial_user_message
        rebuilt = runner.rebuild_session(run, spec, s)
        if name == "vectorise_svg":
            assert rebuilt.artifact is None
            assert rebuilt.passed is None
        else:
            assert rebuilt.artifact is not None
            shown = {k: rebuilt.artifact[k] for k in ("source_sha256", "width", "height")}
            assert shown == {"source_sha256": sha, "width": 20, "height": 10}
            assert rebuilt.artifact["scene"] == rebuilt.state["vector_session"].current.model_dump(mode="json")
            assert rebuilt.passed == rebuilt.artifact  # an unchanged starter that passes the gate is the result

        # A caller's own message or pictures take the opening's place (the arm path passes both).
        brief = {"item_id": item_id}
        given, _ = runner.queue_authoring(s, submit.KINDS[name], brief, models=MODELS, initial_user_message="Mine.")
        spec = engine.RunSpec.model_validate_json(given.spec_json)
        assert spec.initial_user_message == "Mine."
        assert spec.initial_image_refs == []
        given, _ = runner.queue_authoring(s, submit.KINDS[name], brief, models=MODELS, initial_image_refs=[])
        spec = engine.RunSpec.model_validate_json(given.spec_json)
        assert f"artifact://{sha}" in spec.initial_user_message
        assert spec.initial_image_refs == []
