# Operating the mail router

## Delivery states

| State | Worker action | Operator action |
| --- | --- | --- |
| `queued` | Claim when `available_at` is due. A previous temporary error may still be visible. | Inspect queue depth and oldest age if the backlog grows. |
| `processing` | Classify the text unless a prior attempt already saved a recipient. | An expired lease can be reclaimed within the attempt budget. |
| `sending` | The selected department is committed. A single worker attempts SMTP. | Wait for the result. Replaying a POST with a new key could duplicate mail. |
| `sent` | SMTP acknowledged acceptance. | Check the relay or MailHog for downstream delivery. |
| `failed` | A permanent refusal, an internal classification error or exhausted retries ended the job. | Correct the cause and resubmit from the original client with a new key if appropriate. |
| `uncertain` | SMTP disconnected after connection, the sending worker disappeared, or the handoff outcome was otherwise ambiguous. Automatic retries stop. | Search the relay by `Message-ID` before any manual resend. |

A job ID produces a stable `Message-ID` of the form `<job-uuid@domain-of-MAIL_FROM>`. SMTP and PostgreSQL cannot commit atomically. An ambiguous job may have reached the relay, or the worker may have died before issuing SMTP commands. Check the relay log and inbox before deciding to resend. A replay with the same idempotency key returns the existing job while it is retained.

By default, the worker allows three total attempts, including the first one. Model transport failures, SMTP connection failures and temporary SMTP responses receive exponential backoff with jitter. The delay is between 50% and 100% of `min(300, RETRY_SECONDS × 2^(attempt − 1))` seconds. A retry of a known recipient bypasses the model. The worker polls every 0.5 seconds and checks expired leases and retention at most once per 15 seconds between jobs. Shutdown requests stop the next claim and let in-flight work finish. Adjust the container shutdown grace period if raising the timeouts.

## Diagnosis

```sh
docker compose ps
docker compose logs --tail=100 api worker
docker compose exec ollama ollama list
curl -fsS http://127.0.0.1:8000/health/live
curl -fsS http://127.0.0.1:8000/health/ready
curl -fsS http://127.0.0.1:8000/metrics
```

When auth is enabled, include `-H "X-API-Key: $API_KEY"` on the metrics, submit and status requests. The liveness probe checks the HTTP process. Readiness checks database access and schema availability. The worker heartbeat detects a stalled loop. API readiness alone does not guarantee delivery. A stopped worker can leave the API healthy and the queue growing.

All metric values are gauges over the rows currently retained. Scrape one API replica or aggregate identical replicas using `max`. Summing replicas double-counts the queue. The job UUID correlates JSON application logs, status and the SMTP message. It is never a metric label.

| Signal | First checks |
| --- | --- |
| `mail_router_oldest_queued_seconds` growing | Worker health, model load time, SMTP availability and the time of the next retry |
| `mail_router_jobs{state="uncertain"}` above zero | Resolve delivery ambiguity before sending more mail |
| `mail_router_jobs{state="failed"}` growing | Group terminal error codes and inspect the failing dependency |
| `mail_router_fallback` increasing | Check model tag, tool schema and template with `make evaluate` |

For a local breakdown that excludes the original messages, run the following query.

```sh
docker compose exec db psql -U router -d router -c \
  'SELECT state, error, count(*) FROM jobs GROUP BY state, error ORDER BY state'
```

## Configuration and data handling

- Compose publishes HTTP and MailHog UI only on loopback. `compose.host.yml` also binds dependency ports to loopback for local development. The example database password is for local use. Keep the data and model directories outside version control.
- Set `API_KEY` to a high-entropy shared value and use TLS at a trusted ingress outside a local demo. The key authenticates a shared service. It does not isolate tenants. Treat status URLs as private. Restrict docs, probes and metrics at the network boundary.
- The limit defaults to 30 validated submission attempts per IP per fixed minute and a capacity of 1,000 unfinished jobs. PostgreSQL coordinates replicas. Uvicorn ignores forwarded addresses. Behind a reverse proxy, configure trusted client identification and traffic limits at the ingress. Polling, malformed requests and the public documentation require separate edge limits.
- Active jobs contain the sender and ticket text. Terminal transitions clear both fields. The job ID, payload and key digests, routing outcome and timing metadata remain until cleanup, by default 24 hours after completion. Database WAL, backups and the SMTP sink have separate retention. Avoid real personal data in local tests.
- Startup applies ordered SQL files under a PostgreSQL advisory lock. Add new numbered migrations for schema changes. Keep migrations compatible with the previous version during rolling deployments. Back up the database before schema changes. Never share a PostgreSQL data directory between two running database containers.
- `MAIL_FROM` is the envelope sender. For an authenticated external relay, configure `SMTP_STARTTLS=true` together with `SMTP_USERNAME` and `SMTP_PASSWORD` in the worker environment. The Compose worker targets MailHog. Confirm the department addresses, restricted egress and mail policies before any real delivery.
- Keep the number of workers aligned with inference capacity. Each processes one ticket at a time. The default local Ollama instance handles one request at a time. Increasing worker count alone can increase timeouts.
