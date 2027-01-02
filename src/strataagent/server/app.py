"""The application server: `./strata-agent serve` starts the FastAPI backend and serves the built React app.

    ./strata-agent serve [--host 127.0.0.1] [--port 8360]

From strata-python: GET /api/health, GET and PUT /api/settings, GET /api/system, /api/docs, /api/openapi.json,
error answers ({detail, payload}), and the web app's pages. Keel Core routes:

    GET    /api/templates                 every saved template, newest first
    POST   /api/templates                 save a new immutable template version
    DELETE /api/templates/{id}            remove a saved template
    GET    /api/runs                      every run, newest first
    GET    /api/runs/page?after=&limit=   cursor-paged runs (Page[RunSummary])
    GET    /api/reviews?repo=&status=&q=&sort=&order=&after=&limit=   the poller's reviews, filtered, sorted and cursor-paged (Page[ReviewItem])
    POST   /api/reviews/{id}/retry        run a failed review again from where it failed (the next poll pass takes it)
    GET    /api/reviews/summary           counts by status and the repositories, under the same filters
    POST   /api/runs                      queue a new run (from a template or ad-hoc)
    GET    /api/runs/{id}                 one run summary
    DELETE /api/runs/{id}                 remove a run and its events
    GET    /api/runs/{id}/events          ordered RunEvent ledger for a run
    GET    /api/runs/{id}/trace           traces.jsonl export
    GET    /api/runs/{id}/plan            a diagram run's starting picture, the steps before its first turn and its parts
    GET    /api/runs/{id}/questions       the run's clarify gates (what `AskUser` asked), newest first
    GET    /api/runs/{id}/spinoffs        the work the run proposed, and what became of each (answer an approval at /api/gates)
    POST   /api/questions/{id}/replies    answer one (bound to its `bound_digest`); the run resumes
    GET    /api/gates                     everything waiting on a person, all three kinds (`state`, `answerable_by=me`, `cursor`)
    GET    /api/gates/{id}                one gate (`gate_c...` a question, `gate_e...` a vectorisation approval, `gate_s...` a spin-off approval)
    POST   /api/gates/{id}/replies        answer one (an approval names the digest it approves)
    POST   /api/gates/{id}:cancel         close one; the run it parked ends failed
    GET    /api/runs/{id}/transcript      every turn in one text: requests, answers, tokens, cache, tool calls and results
    GET    /api/round-reviews             saved round reviews (docs/round-review.md)
    GET    /api/round-reviews/{run_id}    one review with its kit, pictures and clips
    GET    /api/round-review/triage       Stage 2 template triage verdicts
    POST   /api/round-review/triage       run batch Stage 2 template triage against Flashtap
    GET    /api/round-review/triage/{id}  one Stage 2 template triage verdict
    POST   /api/round-review/triage/{id}/refine  queue a round_template refinement run from the verdict
    POST   /api/round-review/made         review the rounds Flashtap made overnight and hand the findings back
    POST   /api/authoring                 queue an authoring run from a brief, for the worker (`strata-agent submit`)
    POST   /api/artifacts                 upload a picture for a brief to name (the raw bytes as the body)
    GET    /api/artifacts/{sha256}        artifact metadata
    GET    /api/artifacts/{sha256}/raw    raw artifact bytes with media_type
    GET    /api/clusters                  groups of problem reports (`kind=problem`) or learnings (`kind=learning`) that say the same thing, most open blockers first
    GET    /api/clusters/{id}             one group; PATCH sets the status of all its reports at once
    GET    /api/bench/runs                imported ReviewBench runs, the latest first
    GET    /api/bench/runs/{id}           one run: breakdowns, findings and what was missed"""

import datetime
import os
from collections.abc import Sequence
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy.orm import Session
from strata_python import web
from strata_python.contracts import Page
from strata_python.db.web import DbSession, add_database

from strataagent import (
    __version__,
    artifacts,
    clarify,
    clientevents,
    db,
    engine,
    gate_api,
    gates,
    reportclusters,
    settings,
    spinoffs,
    store,
    system,
    worker,
)
from strataagent.authoring import inputs as authoring_inputs
from strataagent.authoring import saved as authoring_saved
from strataagent.authoring import submit as authoring_submit
from strataagent.authoring import verdicts as authoring_verdicts
from strataagent.diagrams import plan
from strataagent.etch import http as etch_http
from strataagent.review import bench_results
from strataagent.review import listing as review_listing
from strataagent.reviewdata import compare as review_compare
from strataagent.roundreview import made as round_made
from strataagent.roundreview import saved as round_saved
from strataagent.roundreview import triage as round_triage
from strataagent.vectorise import agent_harness as vec_agent
from strataagent.vectorise import backends as vec_backends
from strataagent.vectorise import sweep as vec_sweep

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")
LANDING = os.path.join(HERE, "landing.html")
COMMIT = web.source_commit(__file__)  # None when installed from a wheel


def _since(raw: str | None) -> datetime.datetime:
    """An ISO date or time (UTC) from a query string; the day the review_model split went live when there is none."""
    if not raw:
        return review_compare.since_default()
    try:
        return review_compare.parse_since(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"since is an ISO date or time, not {raw!r}") from None


def _arm_ids(
    s: Session, *, model: str | None, served_by: str, tools: str, size: str, since: str | None
) -> set[int] | None:
    """The reviews of one configuration (a row of the Arms page) when `model` is named; else None, which filters nothing."""
    if not model:
        return None
    return review_compare.review_ids(s, since=_since(since), model=model, served_by=served_by, tools=tools, size=size)


def create_app() -> FastAPI:
    app = web.base_app("strata-agent", __version__, settings.SETTINGS, commit=COMMIT)
    web.add_error_handlers(app)
    records = add_database(app, db.PROJECT, default=db.default_url)

    def numbers() -> system.AppNumbers:
        with Session(records.engine()) as s:
            runs, templates, arts = store.counts(s)
        return system.AppNumbers(
            runs=runs,
            templates=templates,
            artifacts=arts,
            home_bytes=system.folder_bytes(settings.SETTINGS.home()),
        )

    web.add_system(app, __version__, commit=COMMIT, folders={"home": settings.SETTINGS.home}, extra=numbers)

    @app.get("/api/templates")
    def get_templates(s: DbSession) -> list[store.TemplateRecord]:
        return store.list_templates(s)

    @app.post("/api/templates")
    def post_template(b: store.TemplateIn, s: DbSession) -> store.TemplateRecord:
        return store.create_template(s, b)

    @app.delete("/api/templates/{template_id}")
    def delete_template(template_id: int, s: DbSession) -> store.TemplateRecord:
        return store.delete_template(s, template_id)

    @app.get("/api/runs")
    def get_runs(s: DbSession) -> list[engine.RunSummary]:
        return store.list_runs(s)

    @app.get("/api/runs/page")
    def get_runs_page(
        s: DbSession, after: int | None = None, limit: Annotated[int, Query(ge=1, le=200)] = 20
    ) -> Page[engine.RunSummary]:
        return store.page_runs(s, after, limit)

    @app.get("/api/runs/stranded")
    def get_stranded_runs(s: DbSession) -> list[store.StrandedRun]:
        return store.stranded_runs(s, settings.stranded_after_s())

    @app.post("/api/runs")
    def post_run(b: store.RunCreateIn, s: DbSession) -> engine.RunSummary:
        return store.create_run_from_input(s, b)

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: int, s: DbSession) -> store.RunInspection:
        return store.get_run(s, run_id)

    @app.delete("/api/runs/{run_id}")
    def delete_run(run_id: int, s: DbSession) -> engine.RunSummary:
        return store.delete_run(s, run_id)

    @app.post("/api/runs/{run_id}/step")
    def post_run_step(run_id: int, s: DbSession) -> engine.RunSummary:
        return worker.step_one(s, run_id)

    @app.post("/api/worker/tick")
    def post_worker_tick(s: DbSession) -> list[engine.RunSummary]:
        return worker.tick(s)

    @app.get("/api/runs/{run_id}/events")
    def get_run_events(run_id: int, s: DbSession) -> list[engine.EventRecord]:
        return engine.list_events(s, run_id)

    @app.get("/api/runs/{run_id}/children")
    def get_run_children(run_id: int, s: DbSession) -> list[engine.RunSummary]:
        return store.list_child_runs(s, run_id)

    @app.get("/api/runs/{run_id}/pictures")
    def get_run_pictures(run_id: int, s: DbSession) -> list[store.RunPicture]:
        return store.run_pictures(s, run_id)

    @app.get("/api/runs/{run_id}/plan")
    def get_run_plan(run_id: int, s: DbSession) -> plan.RunPlan:
        return plan.run_plan(s, run_id)

    @app.get("/api/runs/{run_id}/questions")
    def get_run_questions(run_id: int, s: DbSession) -> list[clarify.ClarifyRecord]:
        return clarify.list_for_run(s, run_id)

    @app.get("/api/runs/{run_id}/spinoffs")
    def get_run_spinoffs(run_id: int, s: DbSession) -> list[spinoffs.SpinoffRecord]:
        return spinoffs.list_for_run(s, run_id)

    @app.post("/api/questions/{gate_id}/replies")
    def post_question_reply(gate_id: int, s: DbSession, body: clarify.ClarifyReply) -> clarify.ClarifyRecord:
        return clarify.reply(s, gate_id, body)

    @app.get("/api/runs/{run_id}/transcript", response_class=PlainTextResponse)
    def get_run_transcript(
        run_id: int, s: DbSession, max_result_chars: Annotated[int, Query(ge=0)] = 0
    ) -> PlainTextResponse:
        """Every turn of a run in one text: the system prompt, each request and answer, tokens and cache, tool calls and results."""
        return PlainTextResponse(
            engine.run_transcript(s, run_id, max_result_chars=max_result_chars), media_type="text/markdown"
        )

    @app.get("/api/runs/{run_id}/trace", response_class=PlainTextResponse)
    def get_run_trace(run_id: int, s: DbSession) -> PlainTextResponse:
        return PlainTextResponse(engine.export_trace_jsonl(s, run_id), media_type="application/x-ndjson")

    picture_body = {"requestBody": {"required": True, "content": {"image/*": {"schema": {"format": "binary"}}}}}

    @app.post("/api/artifacts", openapi_extra=picture_body)
    async def post_artifact(s: DbSession, request: Request) -> artifacts.ArtifactRef:
        """Upload a file for a brief to name (a picture; the type is read from the bytes)."""
        # Only an image type: a browser preflights it, so another site's page cannot post here.
        if not request.headers.get("content-type", "").startswith("image/"):
            raise HTTPException(415, "Send the picture's bytes as the body, with an image/* content type.")
        # Counted as it arrives, so the limit bounds the memory a sender can make us use.
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > authoring_inputs.MAX_UPLOAD_BYTES:
                raise HTTPException(413, f"The upload is over {authoring_inputs.MAX_UPLOAD_BYTES} bytes.")
        return await run_in_threadpool(authoring_inputs.store_upload, s, bytes(data))

    @app.get("/api/artifacts/{sha256}")
    def get_artifact(sha256: str, s: DbSession) -> artifacts.ArtifactRef:
        return artifacts.get_meta(s, sha256)

    @app.get("/api/artifacts/{sha256}/raw")
    def get_artifact_raw(sha256: str, s: DbSession) -> Response:
        ref, data = artifacts.read_bytes(s, sha256)
        return Response(content=data, media_type=ref.media_type)

    @app.get("/api/round-reviews")
    def get_round_reviews(s: DbSession) -> list[round_saved.RoundReviewRow]:
        return round_saved.list_reviews(s)

    @app.get("/api/round-reviews/{run_id}")
    def get_round_review(run_id: int, s: DbSession) -> round_saved.RoundReviewDoc:
        return round_saved.get_review(s, run_id)

    @app.get("/api/round-review/triage")
    def get_round_triage(
        s: DbSession,
        template_id: str | None = None,
        verdict: str | None = None,
        status: str | None = None,
        band: str | None = None,
    ) -> list[round_triage.TriageVerdictOut]:
        return round_triage.list_verdicts(s, template_id=template_id, verdict=verdict, status=status, band=band)

    @app.get("/api/round-review/triage/{verdict_id}")
    def get_round_triage_verdict(verdict_id: int, s: DbSession) -> round_triage.TriageVerdictOut:
        return round_triage.get_verdict(s, verdict_id)

    @app.post("/api/round-review/triage")
    def post_round_triage(b: round_triage.TriageBatchIn, s: DbSession) -> round_triage.TriageBatchOut:
        try:
            return round_triage.run_batch_triage(s, b, enforce_configured_url=True)
        except RuntimeError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e

    @app.post("/api/round-review/made")
    def post_round_review_made(b: round_made.MadeBatchIn, s: DbSession) -> round_made.MadeBatchOut:
        try:
            return round_made.review_made(s, b, enforce_configured_url=True)
        except RuntimeError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e

    @app.post("/api/round-review/triage/{verdict_id}/refine")
    def post_round_triage_refine(
        verdict_id: int, s: DbSession, b: round_triage.RefineRequestIn | None = None
    ) -> round_triage.RefinementQueuedOut:
        req = b or round_triage.RefineRequestIn()
        try:
            return round_triage.queue_refinement(
                s,
                verdict_id=verdict_id,
                flashtap_url=req.flashtap_url,
                enforce_configured_url=True,
                model=req.model,
                review_model=req.review_model,
                sanity_model=req.sanity_model,
                max_turns=req.max_turns,
                max_cost_usd=req.max_cost_usd,
                execute=req.execute,
            )
        except RuntimeError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e

    @app.get("/api/authoring")
    def get_authoring_runs(s: DbSession) -> list[authoring_saved.AuthoringRunRow]:
        return authoring_saved.list_runs(s)

    @app.post("/api/authoring")
    def post_authoring(b: authoring_submit.SubmitIn, s: DbSession) -> engine.RunSummary:
        try:
            return authoring_submit.submit(s, b)
        except RuntimeError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e

    @app.get("/api/authoring/{authoring_run_id}")
    def get_authoring_run(authoring_run_id: int, s: DbSession) -> authoring_saved.AuthoringRunDoc:
        return authoring_saved.get_run(s, authoring_run_id)

    @app.post("/api/authoring/{authoring_run_id}/verdicts")
    def post_authoring_verdict(
        authoring_run_id: int, b: authoring_verdicts.VerdictIn, s: DbSession
    ) -> authoring_verdicts.VerdictOut:
        return authoring_verdicts.record(s, authoring_run_id, b, version=b.version, source=b.source)

    @app.get("/api/vectorise/backends")
    def get_vectorise_backends() -> list[vec_backends.BackendInfo]:
        return vec_backends.list_backends()

    @app.get("/api/vectorise/items")
    def get_vectorise_items(s: DbSession) -> list[vec_sweep.VectorItemSummary]:
        return vec_sweep.list_items(s)

    @app.post("/api/vectorise/items/seed")
    def post_vectorise_seed(s: DbSession) -> list[vec_sweep.VectorItemSummary]:
        return vec_sweep.seed_starter_corpus(s)

    @app.get("/api/vectorise/items/{item_id}")
    def get_vectorise_item(item_id: int, s: DbSession) -> vec_sweep.VectorItemDetail:
        return vec_sweep.get_item_detail(s, item_id)

    @app.post("/api/vectorise/items/{item_id}/sweep")
    def post_vectorise_sweep(
        item_id: int, s: DbSession, b: vec_sweep.SweepRequest | None = None
    ) -> vec_sweep.VectorItemDetail:
        req = b or vec_sweep.SweepRequest()
        return vec_sweep.run_baseline_sweep(s, item_id, backends=req.backends)

    @app.post("/api/vectorise/items/{item_id}/agent")
    def post_vectorise_agent(
        item_id: int, s: DbSession, b: vec_agent.AgentArmRequest | None = None
    ) -> vec_agent.AgentArmResult:
        req = b or vec_agent.AgentArmRequest()
        return vec_agent.run_agent_arm(
            s,
            item_id,
            arm=req.arm,
            policy=req.policy,
            model=req.model,
            priority=req.priority,
            max_turns=req.max_turns,
            require_approval=req.require_approval,
        )

    @app.get("/api/vectorise/items/{item_id}/gates")
    def get_vectorise_gates(item_id: int, s: DbSession) -> list[gates.GateRecord]:
        return gates.list_for_item(s, item_id)

    @app.get("/api/reviews")
    def get_reviews(
        s: DbSession,
        repo: str | None = None,
        status: str | None = None,
        number: int | None = None,
        q: str | None = None,
        sort: review_listing.SortKey = "updated",
        order: review_listing.Order = "desc",
        after: str | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        model: str | None = None,
        served_by: str = "?",
        tools: str = "",
        size: str = "",
        since: str | None = None,
    ) -> Page[review_listing.ReviewItem]:
        ids = _arm_ids(s, model=model, served_by=served_by, tools=tools, size=size, since=since)
        return review_listing.list_reviews(  # a cursor this list did not give out is a ValueError: the app's handler answers 400
            s, repo=repo, status=status, number=number, q=q, sort=sort, order=order, after=after, limit=limit, ids=ids
        )

    @app.get("/api/reviews/arms")
    def get_review_arms(s: DbSession, since: str | None = None, by_size: bool = False) -> list[review_compare.ArmRow]:
        """The review configurations used on real pull requests since `since` (default: the day the model split went live), one row each."""
        return [
            review_compare.ArmRow(**row)
            for row in review_compare.rows(review_compare.build(s, since=_since(since), by_size=by_size))
        ]

    @app.post("/api/reviews/{review_id}/retry")
    def post_review_retry(review_id: int, s: DbSession) -> review_listing.ReviewItem:
        """Run a failed review again from where it failed: the next poll pass takes it (within half an hour)."""
        try:
            return review_listing.request_retry(s, review_id)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        except review_listing.RetryRefused as e:
            raise HTTPException(status_code=409, detail=str(e)) from e

    @app.get("/api/reviews/summary")
    def get_reviews_summary(
        s: DbSession,
        repo: str | None = None,
        number: int | None = None,
        q: str | None = None,
        model: str | None = None,
        served_by: str = "?",
        tools: str = "",
        size: str = "",
        since: str | None = None,
    ) -> review_listing.ReviewSummary:
        ids = _arm_ids(s, model=model, served_by=served_by, tools=tools, size=size, since=since)
        return review_listing.summarise(s, repo=repo, number=number, q=q, ids=ids)

    @app.get("/api/gates")
    def get_gates(
        s: DbSession,
        state: str | None = None,
        answerable_by: str | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        cursor: str | None = None,
    ) -> Page[gate_api.GateView]:
        return gate_api.list_gates(s, state=state, answerable_by=answerable_by, limit=limit, cursor=cursor)

    @app.get("/api/gates/{gate_id}")
    def get_gate(gate_id: str, s: DbSession) -> gate_api.GateView:
        return gate_api.get(s, gate_id)

    @app.post("/api/gates/{gate_id}/replies")
    def post_gate_reply(gate_id: str, s: DbSession, body: gate_api.ReplyRequest) -> gate_api.GateView:
        return gate_api.reply(s, gate_id, body)

    @app.post("/api/gates/{gate_id}:cancel")
    def post_gate_cancel(gate_id: str, s: DbSession) -> gate_api.GateView:
        return gate_api.cancel(s, gate_id)

    @app.get("/api/vectorise/report")
    def get_vectorise_report(s: DbSession) -> vec_agent.PilotReport:
        return vec_agent.build_pilot_report(s)

    @app.get("/api/problems")
    def get_problems(
        s: DbSession,
        run_id: int | None = None,
        priority: str | None = None,
        status: str | None = None,
        after: int | None = None,
        limit: int | None = None,
    ) -> list[store.ProblemReportOut]:
        return store.list_problems(s, run_id=run_id, priority=priority, status=status, after=after, limit=limit)

    @app.get("/api/problems/page")
    def get_problems_page(
        s: DbSession,
        run_id: int | None = None,
        priority: str | None = None,
        status: str | None = None,
        after: int | None = None,
        limit: int = 50,
    ) -> Page[store.ProblemReportOut]:
        return store.page_problems(s, run_id=run_id, priority=priority, status=status, after=after, limit=limit)

    @app.patch("/api/problems/{problem_id}")
    def patch_problem(
        problem_id: int,
        b: store.ProblemReportUpdateIn,
        s: DbSession,
    ) -> store.ProblemReportOut:
        return store.update_problem_status(s, problem_id, b.status)

    # Browsers' faults from every app (`clientevents`); the proxy sends a site's `/_events` to the first.
    @app.post("/api/client-events", status_code=204)
    def post_client_events(batch: clientevents.BatchIn, s: DbSession) -> None:
        clientevents.record(s, batch)

    @app.get("/api/client-events")
    def get_client_events(
        s: DbSession,
        app: str | None = None,
        limit: Annotated[int, Query(ge=1, le=1000)] = 200,
        kind: clientevents.Kind | None = None,
    ) -> list[clientevents.ClientEventOut]:
        return clientevents.recent(s, app, limit, kind)

    @app.patch("/api/client-events/{event_id}")
    def patch_client_event(
        event_id: int, b: clientevents.ClientEventUpdateIn, s: DbSession
    ) -> clientevents.ClientEventOut:
        out = clientevents.set_status(s, event_id, b.status)
        if out is None:
            raise HTTPException(404, f"no client event {event_id}")
        return out

    @app.get("/api/clusters")
    def get_clusters(
        s: DbSession,
        kind: reportclusters.Kind = "problem",
        min_size: int = 1,
        only_open: bool = False,
    ) -> list[reportclusters.ClusterOut]:
        return reportclusters.list_clusters(s, kind, min_size=min_size, only_open=only_open)

    @app.get("/api/clusters/{cluster_id}")
    def get_cluster(cluster_id: int, s: DbSession) -> reportclusters.ClusterOut:
        try:
            return reportclusters.get_cluster(s, cluster_id)
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e.args[0])) from e

    @app.patch("/api/clusters/{cluster_id}")
    def patch_cluster(cluster_id: int, b: reportclusters.ClusterStatusIn, s: DbSession) -> reportclusters.ClusterOut:
        """Set the status of every report in the group (resolve a whole issue at once)."""
        try:
            reportclusters.set_cluster_status(s, cluster_id, b.status)
            return reportclusters.get_cluster(s, cluster_id)
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e.args[0])) from e
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e

    @app.get("/api/learnings")
    def get_learnings(
        s: DbSession,
        run_id: int | None = None,
        category: str | None = None,
        status: str | None = None,
        after: int | None = None,
        limit: int | None = None,
    ) -> list[store.LearningCandidateOut]:
        return store.list_learnings(s, run_id=run_id, category=category, status=status, after=after, limit=limit)

    @app.get("/api/learnings/page")
    def get_learnings_page(
        s: DbSession,
        run_id: int | None = None,
        category: str | None = None,
        status: str | None = None,
        after: int | None = None,
        limit: int = 50,
    ) -> Page[store.LearningCandidateOut]:
        return store.page_learnings(s, run_id=run_id, category=category, status=status, after=after, limit=limit)

    @app.patch("/api/learnings/{learning_id}")
    def patch_learning(
        learning_id: int,
        b: store.LearningStatusUpdateIn,
        s: DbSession,
    ) -> store.LearningCandidateOut:
        return store.update_learning_status(s, learning_id, b.status)

    @app.get("/api/bench/runs")
    def get_bench_runs(s: DbSession) -> list[bench_results.BenchRunSummary]:
        return bench_results.list_runs(s)

    @app.get("/api/bench/runs/{run_id}")
    def get_bench_run(run_id: int, s: DbSession) -> bench_results.BenchRunDetail:
        return bench_results.get_run(s, run_id)

    etch_http.mount(app)  # opt-in; before the catch-all below
    web.add_web(app, STATIC, LANDING)  # last: its catch-all serves the web app at every other path
    return app


def main(argv: Sequence[str] | None = None) -> None:
    web.serve(create_app(), argv, default_port=8360, banner=f"settings and records: {settings.SETTINGS.home()}")
