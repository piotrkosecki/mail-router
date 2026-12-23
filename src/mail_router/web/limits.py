from fastapi import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class BodyLimit:
    """Bound JSON buffering, including requests sent without Content-Length."""

    def __init__(self, app: ASGIApp, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return

        remaining = self.max_bytes

        async def limited_receive() -> Message:
            nonlocal remaining
            event = await receive()
            remaining -= len(event.get("body", b""))
            if remaining < 0:
                raise HTTPException(413, "Request body exceeds the allowed size")
            return event

        await self.app(scope, limited_receive, send)
