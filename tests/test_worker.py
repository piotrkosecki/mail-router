import asyncio
from unittest.mock import AsyncMock

from mail_router.application.delivery import Delivery
from mail_router.application.ports import Classifier, Mailer, Queue, Unavailable
from mail_router.domain.routing import Department, State
from mail_router.worker import consume


class StopOnDelivery:
    def __init__(self, stop):
        self.stop = stop

    async def send(self, job, recipient):
        self.stop.set()


async def test_worker_recovers_and_drains_current_job_on_stop(job):
    queue = AsyncMock(spec=Queue)
    queue.claim.side_effect = [Unavailable, None, job]
    classifier = AsyncMock(spec=Classifier)
    classifier.choose.return_value = Department.IT
    stop = asyncio.Event()
    delivery = Delivery(queue, classifier, StopOnDelivery(stop), 3, 5)
    await asyncio.wait_for(consume(delivery, stop, 0.001), timeout=2)
    queue.maintain.assert_awaited_once()
    queue.finish.assert_awaited_once_with(job, State.SENT, None, 0)
    assert queue.claim.await_count == 3


async def test_preexisting_stop_does_not_claim_work():
    queue = AsyncMock(spec=Queue)
    stop = asyncio.Event()
    stop.set()
    delivery = Delivery(queue, AsyncMock(spec=Classifier), AsyncMock(spec=Mailer), 3, 5)
    await consume(delivery, stop, 1)
    queue.claim.assert_not_awaited()
