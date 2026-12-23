from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID


class Department(StrEnum):
    HR = "human-resources@example.com"
    HELP_DESK = "help-desk@example.com"
    IT = "it@example.com"
    PERSONNEL = "kadry@example.com"
    OTHER = "other@example.com"


class State(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    UNCERTAIN = "uncertain"


class Failure(StrEnum):
    MODEL = "model_unavailable"
    SMTP = "smtp_unavailable"
    REJECTED = "smtp_rejected"
    UNKNOWN = "delivery_unknown"
    INTERRUPTED = "worker_interrupted"
    INTERNAL = "internal_error"


@dataclass(frozen=True, slots=True)
class Message:
    email: str
    body: str


@dataclass(frozen=True, slots=True)
class Job:
    id: UUID
    message: Message
    attempt: int
    recipient: Department | None = None
    fallback: bool = False


@dataclass(frozen=True, slots=True)
class Status:
    id: UUID
    state: State
    attempts: int
    recipient: Department | None = None
    fallback: bool = False
    error: Failure | None = None


def check_address(address: str) -> str:
    if not address.isascii() or not address.isprintable() or any(c in address for c in "<>,; "):
        raise ValueError("Expected a single, plain ASCII email address")
    return address
