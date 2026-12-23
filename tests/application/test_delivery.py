from dataclasses import replace
from unittest.mock import AsyncMock

import pytest

from mail_router.application.delivery import Delivery
from mail_router.application.ports import (
    Classifier,
    LostLease,
    Mailer,
    MailFailure,
    ModelUnavailable,
    Queue,
)
from mail_router.domain.routing import Department, Failure, State


@pytest.fixture
def delivery(job):
    queue = AsyncMock(spec=Queue)
    queue.claim.return_value = job
    classifier = AsyncMock(spec=Classifier)
    classifier.choose.return_value = Department.IT
    return Delivery(queue, classifier, AsyncMock(spec=Mailer), 3, 5)


async def test_empty_queue(delivery):
    delivery.queue.claim.return_value = None
    assert not await delivery.process_one()
    delivery.classifier.choose.assert_not_awaited()


@pytest.mark.parametrize("selection", [None, Department.IT, Department.OTHER])
async def test_single_delivery_and_explicit_fallback(delivery, job, selection):
    delivery.classifier.choose.return_value = selection
    assert await delivery.process_one()
    expected = selection or Department.OTHER
    delivery.queue.begin_delivery.assert_awaited_once_with(job, expected, selection is None)
    delivery.mailer.send.assert_awaited_once_with(job, expected)
    delivery.queue.finish.assert_awaited_once_with(job, State.SENT, None, 0)


async def test_stale_worker_cannot_send(delivery):
    delivery.queue.begin_delivery.side_effect = LostLease
    await delivery.process_one()
    delivery.mailer.send.assert_not_awaited()
    delivery.queue.finish.assert_not_awaited()


async def test_retry_reuses_persisted_selection(delivery, job):
    retry = replace(job, attempt=2, recipient=Department.PERSONNEL)
    delivery.queue.claim.return_value = retry
    await delivery.process_one()
    delivery.classifier.choose.assert_not_awaited()
    delivery.mailer.send.assert_awaited_once_with(retry, Department.PERSONNEL)


@pytest.mark.parametrize(
    ("reason", "state"),
    [
        (Failure.UNKNOWN, State.UNCERTAIN),
        (Failure.REJECTED, State.FAILED),
        (Failure.SMTP, State.QUEUED),
    ],
)
async def test_smtp_failure_policy(delivery, reason, state):
    delivery.mailer.send.side_effect = MailFailure(reason)
    await delivery.process_one()
    _, actual_state, error, delay = delivery.queue.finish.await_args.args
    assert (actual_state, error) == (state, reason)
    assert (2.5 <= delay <= 5) if state == State.QUEUED else delay == 0


@pytest.mark.parametrize("attempt", [1, 2, 3])
async def test_model_outage_has_bounded_backoff(delivery, job, attempt):
    delivery.queue.claim.return_value = replace(job, attempt=attempt)
    delivery.classifier.choose.side_effect = ModelUnavailable
    await delivery.process_one()
    delivery.mailer.send.assert_not_awaited()
    _, state, error, delay = delivery.queue.finish.await_args.args
    assert error == Failure.MODEL
    if attempt == 3:
        assert state == State.FAILED and delay == 0
    else:
        assert state == State.QUEUED
        assert 2.5 * 2 ** (attempt - 1) <= delay <= 5 * 2 ** (attempt - 1)


@pytest.mark.parametrize("stage", ["classifier", "mailer"])
async def test_unexpected_error_is_safe_and_does_not_log_private_data(delivery, stage, caplog):
    failure = RuntimeError("sensitive content")
    if stage == "classifier":
        delivery.classifier.choose.side_effect = failure
        expected = State.FAILED
    else:
        delivery.mailer.send.side_effect = failure
        expected = State.UNCERTAIN
    await delivery.process_one()
    assert delivery.queue.finish.await_args.args[1] == expected
    assert "sensitive content" not in caplog.text
