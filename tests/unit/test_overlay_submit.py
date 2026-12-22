"""Unit tests for idempotent overlay draft submission in `story` and `lesson` authoring kinds."""

import json
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from strataagent import engine, llm
from strataagent.authoring import runner
from strataagent.authoring.kind import KINDS
from strataagent.authoring.kinds import lesson as lk
from strataagent.authoring.kinds import overlay_submit as osb
from strataagent.authoring.kinds import story as sk
from strataagent.lessons import harness as lesson_harness
from strataagent.models import Artifact, AuthoringChoice, AuthoringRun
from tests.unit.test_lessons_task import LESSON
from tests.unit.test_lessons_task import SPEC as LESSON_SPEC
from tests.unit.test_stories import SPEC as STORY_SPEC
from tests.unit.test_stories import STORY, _reading


@contextmanager
def _overlay_server(
    handler_fn: Any,
) -> Generator[tuple[str, list[dict[str, Any]]]]:
    seen: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else None
            seen.append({"method": "POST", "path": self.path, "body": body})
            code, payload = handler_fn(self.path, body)
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format: str, *args: Any) -> None:
            del format, args

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", seen
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=5)


def test_overlay_id_and_review_summary_helpers() -> None:
    assert osb.overlay_id_for("story", {"overlay_id": "Share-Nuts"}, STORY) == "share-nuts"
    assert osb.overlay_id_for("story", {}, {"id": "12-bad"}) == "ov-12-bad"
    assert osb.overlay_id_for("story", {}, {"id": "!!!", "title": "Fallback Title"}) == "fallback-title"
    assert osb.overlay_id_for("story", {"story_id": "Fox_Run"}, {}) == "fox_run"
    assert osb.overlay_id_for("story", {}, {"title": "The Red Fox"}) == "the-red-fox"
    assert osb.overlay_id_for("spoken_lesson", {"skill": "science.plants.parts"}, {}) == "lesson-science-plants-parts"
    assert osb.overlay_id_for("spoken_lesson", {}, {"id": "lesson-plant-parts"}) == "lesson-plant-parts"
    with pytest.raises(ValueError, match="overlay_id"):
        osb.overlay_id_for("story", {}, {})

    assert osb._slug("   !!!") == ""
    assert osb.build_review_summary("spoken_lesson", {}) == {"overlay_kind": "spoken_lesson"}
    summary = osb.build_review_summary(
        "story",
        {
            "judge": {"verdict": "pass", "_gate": {"ok": True}},
            "sanity": {"verdict": "pass", "problems": ["minor note"]},
            "structure": {"score": 0.95, "problems": []},
        },
    )
    assert summary["overlay_kind"] == "story"
    assert summary["judge"] == {"verdict": "pass", "ok": True}
    assert summary["structure"] == {"score": 0.95, "problems": []}


def test_story_and_lesson_submit_passing_drafts_idempotently(db_session: Session, tmp_path: Path) -> None:
    def ok_handler(path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        oid = path.split("/")[4]
        return 201, {"version": {"overlay_id": oid, "version": 1, "content_hash": "feedface12345678"}}

    class StoryScript:
        def __init__(self) -> None:
            self.calls = [
                [llm.LlmToolCall(id="c1", name="write", arguments={"artifact": STORY})],
                [
                    llm.LlmToolCall(id="c2", name="judge", arguments={}),
                    llm.LlmToolCall(id="c3", name="sanity", arguments={}),
                    llm.LlmToolCall(id="c4", name="structure", arguments={}),
                ],
                [
                    llm.LlmToolCall(
                        id="c5",
                        name="Complete",
                        arguments={
                            "status": "done",
                            "summary": "all passed",
                            "criteria": [{"criterion": c, "status": "met", "evidence": "ok"} for c in sk.CRITERIA],
                        },
                    )
                ],
            ]

        def complete(self, _req: llm.LlmRequest) -> llm.LlmResponse:
            return llm.LlmResponse(
                text="",
                tool_calls=self.calls.pop(0),
                tokens_in=10,
                tokens_out=10,
                cost_usd=0.001,
                resolved_model="mock",
            )

        def submit_async(self, _req: llm.LlmRequest) -> int:
            raise AssertionError("sync only")

        def poll_async(self, _job_id: int) -> llm.LlmResponse | None:
            return None

    class LessonScript:
        def __init__(self) -> None:
            self.calls = [
                [llm.LlmToolCall(id="l1", name="write", arguments={"artifact": LESSON | {"status": "draft"}})],
                [
                    llm.LlmToolCall(id="l2", name="judge", arguments={}),
                    llm.LlmToolCall(id="l3", name="sanity", arguments={}),
                ],
                [
                    llm.LlmToolCall(
                        id="l4",
                        name="Complete",
                        arguments={
                            "status": "done",
                            "summary": "all passed",
                            "criteria": [{"criterion": c, "status": "met", "evidence": "ok"} for c in lk.CRITERIA],
                        },
                    )
                ],
            ]

        def complete(self, _req: llm.LlmRequest) -> llm.LlmResponse:
            return llm.LlmResponse(
                text="",
                tool_calls=self.calls.pop(0),
                tokens_in=10,
                tokens_out=10,
                cost_usd=0.001,
                resolved_model="mock",
            )

        def submit_async(self, _req: llm.LlmRequest) -> int:
            raise AssertionError("sync only")

        def poll_async(self, _job_id: int) -> llm.LlmResponse | None:
            return None

    with _overlay_server(ok_handler) as (base, seen):
        # Story run submits once and retry is idempotent
        story_res, _ = runner.run_authoring(
            db_session,
            KINDS["story"],
            {**STORY_SPEC, "overlay_id": "share-nuts", "_flashtap_url": base},
            models={"author": "m", "judge": "m", "sanity": "m"},
            llm_client=StoryScript(),
            reader_fns={
                "judge": lambda _b, _a, _m, _p: {**_reading(), "_gate": {"ok": True, "why": []}},
                "sanity": lambda _b, _a, _m, _p: {"verdict": "pass", "problems": []},
                "structure": lambda _b, _a, _m, _p: {"score": 0.95, "problems": []},
            },
            root=tmp_path,
            code_mode="off",
        )
        assert story_res.approved is True
        assert len(seen) == 1
        assert seen[0]["path"] == "/api/v1/overlays/share-nuts/versions"
        assert seen[0]["body"]["overlay_kind"] == "story"
        assert seen[0]["body"]["author"] == "strata-agent"
        assert seen[0]["body"]["review_summary"]["structure"]["score"] == 0.95
        choice = db_session.scalars(
            select(AuthoringChoice).where(AuthoringChoice.authoring_run_id == story_res.authoring_run_id)
        ).one()
        assert choice.adoption.startswith("overlay draft saved to flashtap: share-nuts@1")
        # Calling record_result again reuses stored artifact without posting twice
        story_run = db_session.get_one(engine.AgentRun, story_res.run.id)
        story_spec = engine.RunSpec.model_validate_json(story_run.spec_json)
        rebuilt = runner.rebuild_session(story_run, story_spec, db_session, root=tmp_path)
        again = sk.record_result(db_session, rebuilt, story_run, tmp_path)
        assert again is not None
        assert again["overlay_id"] == "share-nuts"
        assert len(seen) == 1

        # Lesson run submits once to spoken_lesson overlay endpoint
        lesson_res, _ = runner.run_authoring(
            db_session,
            KINDS["lesson"],
            {**LESSON_SPEC, "_flashtap_url": base},
            models={"author": "m", "judge": "m", "sanity": "m"},
            llm_client=LessonScript(),
            reader_fns={
                "judge": lambda _b, _a, _m, _p: {"verdict": "pass", "_gate": {"ok": True, "why": []}},
                "sanity": lambda _b, _a, _m, _p: {
                    "verdict": "pass",
                    "problems": [],
                    **dict.fromkeys(lesson_harness.SANITY_FLAGS, True),
                },
            },
            root=tmp_path,
            code_mode="off",
        )
        assert lesson_res.approved is True
        assert len(seen) == 2
        assert seen[1]["path"].startswith("/api/v1/overlays/lesson-")
        assert seen[1]["body"]["overlay_kind"] == "spoken_lesson"
        assert (
            db_session.scalars(select(Artifact).where(Artifact.kind == osb.LESSON_SUBMISSION_ARTIFACT_KIND)).first()
            is not None
        )
        assert db_session.get_one(AuthoringRun, lesson_res.authoring_run_id).status == "done"

        # Without flashtap_url, record_result is a no-op
        rebuilt.brief["_flashtap_url"] = ""
        assert (
            osb.record_overlay_result(
                db_session,
                rebuilt,
                story_run,
                tmp_path,
                overlay_kind="story",
                submission_artifact_kind=osb.STORY_SUBMISSION_ARTIFACT_KIND,
            )
            is None
        )
        # Passing nothing (unapproved session) is also a no-op
        unapproved_run = engine.create_run(
            db_session,
            engine.RunSpec(
                template_name="authoring.story",
                system_prompt="s",
                model="m",
                priority="high",
                initial_user_message="u",
            ),
        )
        unapproved_sess = runner.new_session(
            KINDS["story"], {"_flashtap_url": base}, {"author": "m", "judge": "m", "sanity": "m"}
        )
        assert (
            osb.record_overlay_result(
                db_session,
                unapproved_sess,
                unapproved_run,
                tmp_path,
                overlay_kind="story",
                submission_artifact_kind=osb.STORY_SUBMISSION_ARTIFACT_KIND,
            )
            is None
        )
        osb._ensure_adoption(db_session, None, {})

    # Non-object JSON response raises clearly
    with (
        _overlay_server(lambda _p, _b: (201, ["bad"])) as (bad_base, _),
        pytest.raises(RuntimeError, match="non-object JSON"),
    ):
        osb.submit_overlay_draft(bad_base, "x", overlay_kind="story", spec=STORY, author_run_id="1")

    # Incomplete acknowledgement never stores a submission artifact (stays retryable)
    for bad_ack in (
        {},
        {"version": {"version": True, "content_hash": "abc"}},
        {"version": {"version": 1, "content_hash": ""}},
    ):
        with _overlay_server(lambda _p, _b, ack=bad_ack: (201, ack)) as (ack_base, _):
            bad_sess = runner.new_session(
                KINDS["story"],
                {"overlay_id": "share-nuts", "_flashtap_url": ack_base},
                {"author": "m", "judge": "m", "sanity": "m"},
            )
            bad_sess.passed = STORY
            bad_sess.passed_version = 1
            bad_run = engine.create_run(
                db_session,
                engine.RunSpec(
                    template_name="authoring.story",
                    system_prompt="s",
                    model="m",
                    priority="high",
                    initial_user_message="u",
                ),
            )
            with pytest.raises(RuntimeError, match=r"version|content_hash"):
                osb.record_overlay_result(
                    db_session,
                    bad_sess,
                    bad_run,
                    tmp_path,
                    overlay_kind="story",
                    submission_artifact_kind=osb.STORY_SUBMISSION_ARTIFACT_KIND,
                )
            assert (
                db_session.scalars(
                    select(Artifact).where(
                        Artifact.kind == osb.STORY_SUBMISSION_ARTIFACT_KIND,
                        Artifact.produced_by_run_id == bad_run.id,
                    )
                ).first()
                is None
            )
