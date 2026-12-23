import logging
from secrets import compare_digest
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from fastapi.security import APIKeyHeader

from mail_router.application.ports import Busy, DuplicateKey, Inbox, RateLimited
from mail_router.domain.routing import Message, State, Status
from mail_router.web.schemas import Error, Receipt, RouteRequest


def inbox(request: Request) -> Inbox:
    return cast(Inbox, request.state.inbox)


def authorize(
    request: Request,
    key: Annotated[str | None, Depends(APIKeyHeader(name="X-API-Key", auto_error=False))],
) -> None:
    expected = request.state.settings.api_key
    if expected and not compare_digest((key or "").encode(), expected.get_secret_value().encode()):
        raise HTTPException(401, "Invalid API key")


Store = Annotated[Inbox, Depends(inbox)]


async def submit(
    payload: RouteRequest,
    request: Request,
    response: Response,
    store: Store,
    idempotency_key: Annotated[
        str | None, Header(min_length=1, max_length=128, pattern=r"^[!-~]+$")
    ] = None,
) -> Receipt:
    """Enqueue a ticket. Reuse an Idempotency-Key only with identical content."""
    client = request.client.host if request.client else "unknown"
    try:
        job_id = await store.submit(
            Message(payload.email, payload.message), idempotency_key, client
        )
    except DuplicateKey as exc:
        raise HTTPException(409, "Idempotency key already used for a different request") from exc
    except RateLimited as exc:
        raise HTTPException(
            429, "Rate limit exceeded", headers={"Retry-After": str(exc.retry_after)}
        ) from exc
    except Busy as exc:
        raise HTTPException(503, "Queue full", headers={"Retry-After": "10"}) from exc

    location = str(request.app.url_path_for("job_status", job_id=job_id))
    response.headers["Location"] = location
    logging.getLogger(__name__).info("job_accepted", extra={"job_id": str(job_id)})
    return Receipt(id=job_id, status_url=location)


async def job_status(job_id: UUID, store: Store, response: Response) -> Status:
    """Inspect delivery without exposing the original email address or message."""
    status = await store.get(job_id)
    if status is None:
        raise HTTPException(404, "Job not found")
    response.headers["Cache-Control"] = "no-store"
    return status


async def live() -> dict[str, str]:
    return {"status": "alive"}


async def ready(store: Store) -> dict[str, str]:
    await store.ping()
    return {"status": "ready"}


async def metrics(store: Store) -> PlainTextResponse:
    stats = await store.statistics()
    lines = ["# TYPE mail_router_jobs gauge"]
    lines.extend(f'mail_router_jobs{{state="{state}"}} {stats[state]}' for state in State)
    for name in ("fallback", "oldest_queued_seconds"):
        lines.extend([f"# TYPE mail_router_{name} gauge", f"mail_router_{name} {stats[name]}"])
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


def routes() -> APIRouter:
    router = APIRouter()
    protected = APIRouter(
        dependencies=[Depends(authorize)],
        responses={401: {"model": Error}, 503: {"model": Error}, 422: {"model": Error}},
    )
    protected.add_api_route(
        "/api/v1/route",
        submit,
        methods=["POST"],
        status_code=202,
        responses={409: {"model": Error}, 413: {"model": Error}, 429: {"model": Error}},
    )
    protected.add_api_route("/api/v1/jobs/{job_id}", job_status, responses={404: {"model": Error}})
    protected.add_api_route("/metrics", metrics, response_class=PlainTextResponse)
    router.include_router(protected)
    router.add_api_route("/health/live", live)
    router.add_api_route("/health/ready", ready)
    return router
