import asyncio
import os
from dataclasses import replace
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from mail_router.application.ports import Busy, DuplicateKey, LostLease, RateLimited
from mail_router.config import Settings
from mail_router.domain.routing import Department, Failure, State
from mail_router.infrastructure.postgres import open_queue

pytestmark = pytest.mark.integration


@pytest.fixture
async def queue():
    dsn = os.getenv("TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests")
    name = f"router_test_{uuid4().hex}"
    identifier = sql.Identifier(name)
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as db:
        await db.execute(sql.SQL("CREATE DATABASE {}").format(identifier))
        try:
            settings = Settings(
                _env_file=None,
                database_url=make_conninfo(dsn, dbname=name),
                max_attempts=3,
                retention_hours=24,
                rate_per_minute=30,
                queue_capacity=20,
            )
            async with open_queue(settings) as store:
                yield store
        finally:
            await db.execute(sql.SQL("DROP DATABASE {}").format(identifier))


async def expire(queue):
    async with queue.connection() as db:
        await db.execute("UPDATE jobs SET available_at = now() - interval '1 minute'")


async def test_concurrent_replays_create_one_job(queue, message):
    await queue.migrate()
    ids = await asyncio.gather(*(queue.submit(message, "token", str(i)) for i in range(12)))
    assert len(set(ids)) == 1
    with pytest.raises(DuplicateKey):
        await queue.submit(replace(message, body="different"), "token", "client")
    workers = await asyncio.gather(*(queue.claim() for _ in range(8)))
    assert [job.id for job in workers if job] == [ids[0]]


async def test_crash_recovery_and_fencing(queue, message):
    job_id = await queue.submit(message, None, "client")
    stale = await queue.claim()
    await expire(queue)
    await queue.maintain()
    current = await queue.claim()
    assert current.attempt == 2
    with pytest.raises(LostLease):
        await queue.begin_delivery(stale, Department.IT, False)
    await queue.begin_delivery(current, Department.OTHER, True)
    await expire(queue)
    await queue.maintain()
    assert await queue.claim() is None
    status = await queue.get(job_id)
    assert status.state == State.UNCERTAIN and status.error == Failure.UNKNOWN
    assert status.fallback
    with pytest.raises(LostLease):
        await queue.finish(current, State.SENT)


async def test_delayed_retry_scrubbing_and_retention(queue, message):
    job_id = await queue.submit(message, "key", "client")
    first = await queue.claim()
    await queue.begin_delivery(first, Department.IT, False)
    await queue.finish(first, State.QUEUED, Failure.SMTP, 300)
    assert await queue.claim() is None
    await expire(queue)
    retry = await queue.claim()
    assert retry.recipient == Department.IT
    await queue.begin_delivery(retry, retry.recipient, False)
    await queue.finish(retry, State.SENT)
    assert (await queue.statistics())["sent"] == 1
    assert await queue.submit(message, "key", "client") == job_id
    async with queue.connection() as db:
        assert await (await db.execute("SELECT email, body FROM jobs")).fetchone() == (None, None)
        await db.execute("UPDATE jobs SET finished_at = now() - interval '25 hours'")
    await queue.maintain()
    assert await queue.get(job_id) is None


async def test_rate_limit_and_capacity(queue, message):
    queue.settings.rate_per_minute = 1
    queue.settings.queue_capacity = 1
    await queue.submit(message, None, "client")
    with pytest.raises(RateLimited) as error:
        await queue.submit(message, None, "client")
    assert 1 <= error.value.retry_after <= 60
    with pytest.raises(Busy):
        await queue.submit(message, None, "other")


async def test_exhausted_worker_crash_is_terminal(queue, message):
    queue.settings.max_attempts = 1
    job_id = await queue.submit(message, None, "client")
    await queue.claim()
    await expire(queue)
    await queue.maintain()
    assert await queue.claim() is None
    status = await queue.get(job_id)
    assert status.state == State.FAILED and status.error == Failure.INTERRUPTED


async def test_committed_job_survives_closing_api_pool(queue, message):
    async with open_queue(queue.settings) as api:
        await api.ping()
        job_id = await api.submit(message, "token", "client")
    job = await queue.claim()
    assert job.id == job_id and job.message == message


async def test_queued_age_metrics_and_unknown_job(queue, message):
    assert await queue.get(uuid4()) is None
    await queue.submit(message, None, "client")
    stats = await queue.statistics()
    assert stats["queued"] == 1
    assert stats["oldest_queued_seconds"] >= 0
