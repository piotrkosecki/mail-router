import asyncio
import logging
import signal
from time import monotonic

from mail_router.application.delivery import Delivery
from mail_router.application.ports import Unavailable
from mail_router.config import Settings
from mail_router.health import heartbeat
from mail_router.infrastructure.ollama import open_classifier
from mail_router.infrastructure.postgres import open_queue
from mail_router.infrastructure.smtp import SmtpMailer
from mail_router.observability import configure_logging


async def run(settings: Settings) -> None:
    configure_logging()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    async with open_queue(settings) as queue, open_classifier(settings) as classifier:
        delivery = Delivery(
            queue, classifier, SmtpMailer(settings), settings.max_attempts, settings.retry_seconds
        )
        await consume(delivery, stop, settings.poll_seconds)


async def consume(delivery: Delivery, stop: asyncio.Event, poll_seconds: float) -> None:
    next_cleanup = 0.0
    while not stop.is_set():
        try:
            if monotonic() >= next_cleanup:
                await delivery.queue.maintain()
                next_cleanup = monotonic() + 15
            heartbeat()
            if await delivery.process_one():
                continue
        except Unavailable:
            logging.getLogger(__name__).error("queue_unavailable")
        try:
            await asyncio.wait_for(stop.wait(), timeout=poll_seconds)
        except TimeoutError:
            pass


if __name__ == "__main__":
    asyncio.run(run(Settings()))
