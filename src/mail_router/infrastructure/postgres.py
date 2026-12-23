import hashlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool, PoolTimeout

from mail_router.application.ports import Busy, DuplicateKey, LostLease, RateLimited, Unavailable
from mail_router.config import Settings
from mail_router.domain.routing import Department, Failure, Job, Message, State, Status


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class PostgresQueue:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.pool = AsyncConnectionPool(
            settings.database_url.get_secret_value(),
            open=False,
            min_size=1,
            max_size=8,
            check=AsyncConnectionPool.check_connection,
            timeout=3,
            kwargs={"connect_timeout": 3, "options": "-c statement_timeout=5000"},
        )

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[AsyncConnection[tuple[Any, ...]]]:
        try:
            async with self.pool.connection() as conn:
                yield conn
        except (psycopg.Error, PoolTimeout, TimeoutError) as exc:
            raise Unavailable from exc

    async def migrate(self) -> None:
        async with self.connection() as db:
            await db.execute("SELECT pg_advisory_xact_lock(47301)")
            await db.execute("CREATE TABLE IF NOT EXISTS migrations (name text PRIMARY KEY)")
            rows = await db.execute("SELECT name FROM migrations")
            applied = {row[0] async for row in rows}
            for file in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
                if file.name not in applied:
                    await db.execute(file.read_text())
                    await db.execute("INSERT INTO migrations VALUES (%s)", (file.name,))

    async def ping(self) -> None:
        async with self.connection() as db:
            await db.execute("SELECT id FROM jobs LIMIT 0")

    async def submit(self, message: Message, key: str | None, client: str) -> UUID:
        signature = digest(f"{message.email}\0{message.body}")
        async with self.connection() as db:
            window = await db.execute(
                """
                INSERT INTO request_windows VALUES (%s, date_trunc('minute', now()), 1)
                ON CONFLICT (client_hash) DO UPDATE SET
                    requests = CASE WHEN request_windows.start_at = excluded.start_at
                                    THEN request_windows.requests + 1 ELSE 1 END,
                    start_at = excluded.start_at
                RETURNING requests, ceil(extract(epoch FROM start_at + interval '1 minute' - now()))
                """,
                (digest(client),),
            )
            usage = await window.fetchone()
            assert usage
            if usage[0] > self.settings.rate_per_minute:
                raise RateLimited(max(1, int(usage[1])))

            # Serialize only short admission transactions, never inference or SMTP.
            await db.execute("SELECT pg_advisory_xact_lock(47302)")
            key_hash = digest(key) if key else None
            if key_hash:
                previous = await db.execute(
                    "SELECT id, payload_hash FROM jobs WHERE key_hash = %s", (key_hash,)
                )
                existing = await previous.fetchone()
                if existing:
                    if existing[1] != signature:
                        raise DuplicateKey
                    return UUID(str(existing[0]))

            active = await db.execute("SELECT count(*) FROM jobs WHERE finished_at IS NULL")
            count = await active.fetchone()
            if count and count[0] >= self.settings.queue_capacity:
                raise Busy
            job_id = uuid4()
            await db.execute(
                "INSERT INTO jobs (id, key_hash, payload_hash, email, body) "
                "VALUES (%s,%s,%s,%s,%s)",
                (job_id, key_hash, signature, message.email, message.body),
            )
            return job_id

    async def get(self, job_id: UUID) -> Status | None:
        async with self.connection() as db:
            result = await db.execute(
                "SELECT state, attempts, recipient, fallback, error FROM jobs WHERE id = %s",
                (job_id,),
            )
            row = await result.fetchone()
            if row is None:
                return None
            state, attempts, recipient, fallback, error = row
            return Status(
                job_id,
                State(state),
                attempts,
                Department(recipient) if recipient else None,
                fallback,
                Failure(error) if error else None,
            )

    async def claim(self) -> Job | None:
        async with self.connection() as db:
            result = await db.execute(
                """
                WITH candidate AS (
                    SELECT id FROM jobs WHERE state = 'queued' AND available_at <= now()
                    ORDER BY available_at, id FOR UPDATE SKIP LOCKED LIMIT 1
                )
                UPDATE jobs j SET state = 'processing', attempts = attempts + 1, error = NULL,
                    available_at = now() + make_interval(secs => %s)
                FROM candidate c WHERE j.id = c.id
                RETURNING j.id, email, body, attempts, recipient, fallback
                """,
                (self.settings.lease_seconds,),
            )
            row = await result.fetchone()
            if row is None:
                return None
            job_id, email, body, attempt, recipient, fallback = row
            return Job(
                job_id,
                Message(email, body),
                attempt,
                Department(recipient) if recipient else None,
                fallback,
            )

    async def begin_delivery(self, job: Job, recipient: Department, fallback: bool) -> None:
        async with self.connection() as db:
            result = await db.execute(
                """
                UPDATE jobs SET state = 'sending', recipient = %s, fallback = %s,
                    available_at = now() + make_interval(secs => %s)
                WHERE id = %s AND attempts = %s AND state = 'processing' AND available_at > now()
                """,
                (recipient.value, fallback, self.settings.smtp_timeout + 30, job.id, job.attempt),
            )
            if result.rowcount != 1:
                raise LostLease

    async def finish(
        self, job: Job, state: State, error: Failure | None = None, delay: float = 0
    ) -> None:
        async with self.connection() as db:
            result = await db.execute(
                """
                UPDATE jobs SET state = %(state)s, error = %(error)s,
                    available_at = now() + make_interval(secs => %(delay)s),
                    finished_at = CASE WHEN %(retry)s THEN NULL ELSE now() END,
                    email = CASE WHEN %(retry)s THEN email END,
                    body = CASE WHEN %(retry)s THEN body END
                WHERE id = %(id)s AND attempts = %(attempt)s AND state IN ('processing', 'sending')
                """,
                dict(
                    state=state.value,
                    error=error.value if error else None,
                    delay=delay,
                    retry=state == State.QUEUED,
                    id=job.id,
                    attempt=job.attempt,
                ),
            )
            if result.rowcount != 1:
                raise LostLease

    async def maintain(self) -> None:
        async with self.connection() as db:
            await db.execute(
                """
                UPDATE jobs SET state = 'queued', error = 'worker_interrupted'
                WHERE state = 'processing' AND available_at <= now() AND attempts < %s
                """,
                (self.settings.max_attempts,),
            )
            await db.execute(
                """
                UPDATE jobs SET finished_at = now(), email = NULL, body = NULL,
                    state = CASE WHEN state = 'sending' THEN 'uncertain' ELSE 'failed' END,
                    error = CASE WHEN state = 'sending' THEN 'delivery_unknown'
                                 ELSE 'worker_interrupted' END
                WHERE state IN ('processing', 'sending') AND available_at <= now()
                """
            )
            await db.execute(
                "DELETE FROM jobs WHERE finished_at < now() - make_interval(hours => %s)",
                (self.settings.retention_hours,),
            )
            await db.execute(
                "DELETE FROM request_windows WHERE start_at < now() - interval '2 min'"
            )

    async def statistics(self) -> dict[str, int]:
        async with self.connection() as db:
            result = await db.execute(
                """
                SELECT state, count(*), count(*) FILTER (WHERE fallback),
                    max(extract(epoch FROM now() - created_at)) FROM jobs GROUP BY state
                """
            )
            stats = {state.value: 0 for state in State}
            stats.update(fallback=0, oldest_queued_seconds=0)
            async for state, count, fallback, oldest in result:
                stats[state] = count
                stats["fallback"] += fallback
                if state == State.QUEUED:
                    stats["oldest_queued_seconds"] = int(oldest)
            return stats


@asynccontextmanager
async def open_queue(settings: Settings) -> AsyncIterator[PostgresQueue]:
    queue = PostgresQueue(settings)
    async with queue.pool:
        await queue.migrate()
        yield queue
