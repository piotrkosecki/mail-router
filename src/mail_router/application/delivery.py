import logging
from dataclasses import dataclass
from random import uniform

from mail_router.application.ports import (
    Classifier,
    LostLease,
    Mailer,
    MailFailure,
    ModelUnavailable,
    Queue,
)
from mail_router.domain.routing import Department, Failure, Job, State


@dataclass(frozen=True)
class Delivery:
    queue: Queue
    classifier: Classifier
    mailer: Mailer
    max_attempts: int
    retry_seconds: float

    async def process_one(self) -> bool:
        job = await self.queue.claim()
        if job is None:
            return False

        log = logging.LoggerAdapter(
            logging.getLogger(__name__), {"job_id": str(job.id), "attempt": job.attempt}
        )
        log.info("job_claimed")
        try:
            state, error = await self._deliver(job)
            delay = 0.0
            if state == State.QUEUED:
                if job.attempt >= self.max_attempts:
                    state = State.FAILED
                else:
                    delay = min(300, self.retry_seconds * 2 ** (job.attempt - 1)) * uniform(0.5, 1)
            await self.queue.finish(job, state, error, delay)
            log.log(
                logging.INFO if error is None else logging.WARNING,
                "job_%s %s",
                state,
                error or "ok",
            )
        except LostLease:
            log.warning("job_lease_lost")
        return True

    async def _deliver(self, job: Job) -> tuple[State, Failure | None]:
        recipient, fallback = job.recipient, job.fallback
        if recipient is None:
            try:
                selection = await self.classifier.choose(job.message.body)
            except ModelUnavailable:
                return State.QUEUED, Failure.MODEL
            except Exception as exc:
                logging.getLogger(__name__).error(
                    "classifier_error",
                    extra={"job_id": str(job.id), "error_type": type(exc).__name__},
                )
                return State.FAILED, Failure.INTERNAL
            recipient, fallback = selection or Department.OTHER, selection is None

        # Fence stale workers and persist the choice before crossing the SMTP boundary.
        await self.queue.begin_delivery(job, recipient, fallback)
        try:
            await self.mailer.send(job, recipient)
        except MailFailure as exc:
            match exc.reason:
                case Failure.SMTP:
                    return State.QUEUED, exc.reason
                case Failure.REJECTED:
                    return State.FAILED, exc.reason
                case _:
                    return State.UNCERTAIN, exc.reason
        except Exception as exc:
            logging.getLogger(__name__).error(
                "mailer_error", extra={"job_id": str(job.id), "error_type": type(exc).__name__}
            )
            return State.UNCERTAIN, Failure.UNKNOWN
        return State.SENT, None
