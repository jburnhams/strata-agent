"""Optional authenticated Etch HTTP operations. No operation executes a model."""

import hmac
from typing import Annotated, NoReturn

from fastapi import Depends, FastAPI, Header, HTTPException
from strata_python.db.web import DbSession

from strataagent.authoring.verdicts import VerdictOut
from strataagent.etch import service
from strataagent.etch.contract import ConsumeDrawing, DrawingStatus, DrawingVerdict, RetryDrawing, SubmitDrawing


def _raise(error: KeyError) -> NoReturn:
    raise HTTPException(status_code=404, detail=str(error.args[0])) from error


def auth(authorization: Annotated[str | None, Header()] = None) -> None:
    cfg = service.configuration()
    token = cfg.auth_token.get_secret_value() if cfg.auth_token else ""
    if not cfg.enabled or not token:
        raise HTTPException(status_code=503, detail="Etch service is not enabled.")
    if not authorization or not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        raise HTTPException(
            status_code=401, detail="Bearer authentication is required.", headers={"WWW-Authenticate": "Bearer"}
        )


def mount(app: FastAPI) -> None:
    """Mount only when explicitly enabled; invalid enabled configuration raises at startup."""
    if not service.configuration().enabled:
        return

    @app.post("/api/etch/drawings", response_model=DrawingStatus, status_code=202, dependencies=[Depends(auth)])
    def submit(body: SubmitDrawing, s: DbSession) -> DrawingStatus:
        try:
            return service.accept(s, body)
        except KeyError as error:
            _raise(error)

    @app.get("/api/etch/drawings/{drawing_id}", response_model=DrawingStatus, dependencies=[Depends(auth)])
    def poll(drawing_id: str, s: DbSession) -> DrawingStatus:
        try:
            return service.status(s, drawing_id)
        except KeyError as error:
            _raise(error)

    @app.post("/api/etch/drawings/{drawing_id}/cancel", response_model=DrawingStatus, dependencies=[Depends(auth)])
    def cancel(drawing_id: str, s: DbSession) -> DrawingStatus:
        try:
            return service.cancel(s, drawing_id)
        except KeyError as error:
            _raise(error)

    @app.post(
        "/api/etch/drawings/{drawing_id}/retry",
        response_model=DrawingStatus,
        status_code=202,
        dependencies=[Depends(auth)],
    )
    def retry(drawing_id: str, s: DbSession, _body: RetryDrawing) -> DrawingStatus:
        try:
            return service.retry(s, drawing_id)
        except KeyError as error:
            _raise(error)

    @app.post("/api/etch/drawings/{drawing_id}/consume", response_model=DrawingStatus, dependencies=[Depends(auth)])
    def consume(drawing_id: str, body: ConsumeDrawing, s: DbSession) -> DrawingStatus:
        """The receipt makes Etch responsible for preserving and approving its own copy."""
        try:
            return service.consume(s, drawing_id, body)
        except KeyError as error:
            _raise(error)

    @app.post("/api/etch/drawings/{drawing_id}/verdict", response_model=VerdictOut, dependencies=[Depends(auth)])
    def verdict(drawing_id: str, body: DrawingVerdict, s: DbSession) -> VerdictOut:
        """A person approved, edited or rejected the picture in Etch. Send it again to change it; the newest stands."""
        try:
            return service.verdict(s, drawing_id, body)
        except KeyError as error:
            _raise(error)
