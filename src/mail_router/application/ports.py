from typing import Protocol
from uuid import UUID

from mail_router.domain.routing import Department, Failure, Job, Message, State, Status


class DuplicateKey(Exception):
    """The idempotency key already refers to different content."""


class Busy(Exception):
    """Admission would exceed the queue capacity."""


class RateLimited(Exception):
    def __init__(self, retry_after: int):
        self.retry_after = retry_after


class Unavailable(Exception):
    """Queue storage is temporarily unavailable."""


class LostLease(Exception):
    """Another worker recovered this attempt."""


class ModelUnavailable(Exception):
    pass


class MailFailure(Exception):
    def __init__(self, reason: Failure):
        self.reason = reason


class Inbox(Protocol):
    async def submit(self, message: Message, key: str | None, client: str) -> UUID: ...
    async def get(self, job_id: UUID) -> Status | None: ...
    async def ping(self) -> None: ...
    async def statistics(self) -> dict[str, int]: ...


class Queue(Protocol):
    async def maintain(self) -> None: ...
    async def claim(self) -> Job | None: ...
    async def begin_delivery(self, job: Job, recipient: Department, fallback: bool) -> None: ...
    async def finish(
        self, job: Job, state: State, error: Failure | None = None, delay: float = 0
    ) -> None: ...


class Classifier(Protocol):
    async def choose(self, body: str) -> Department | None: ...


class Mailer(Protocol):
    async def send(self, job: Job, recipient: Department) -> None: ...
