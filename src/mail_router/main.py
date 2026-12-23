import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from mail_router.application.ports import Inbox, Unavailable
from mail_router.config import Settings
from mail_router.infrastructure.postgres import open_queue
from mail_router.observability import configure_logging
from mail_router.web.api import routes
from mail_router.web.limits import BodyLimit


async def validation_error(request: Request, exc: Exception) -> JSONResponse:
    # Do not echo rejected email addresses or ticket bodies.
    assert isinstance(exc, RequestValidationError)
    fields = {"email", "message", "job_id", "idempotency-key"}
    problems = []
    for error in exc.errors()[:5]:
        location = error["loc"][-1] if error["loc"] else None
        field = location if location in fields else "request"
        problems.append(f"{field}: {error['type']}")
    return JSONResponse({"detail": ", ".join(problems)}, status_code=422)


async def queue_error(request: Request, exc: Exception) -> JSONResponse:
    logging.getLogger(__name__).error("queue_unavailable")
    return JSONResponse(
        {"detail": "Queue unavailable"}, status_code=503, headers={"Retry-After": "5"}
    )


def create_app(settings: Settings | None = None, inbox: Inbox | None = None) -> FastAPI:
    config = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[dict[str, object]]:
        configure_logging()
        if inbox is not None:
            yield {"settings": config, "inbox": inbox}
        else:
            async with open_queue(config) as queue:
                yield {"settings": config, "inbox": queue}

    app = FastAPI(
        title="AI Mail Router",
        version="2.0.0",
        docs_url="/api/v1/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(Unavailable, queue_error)
    app.add_middleware(BodyLimit, max_bytes=65536)
    app.include_router(routes())
    return app
