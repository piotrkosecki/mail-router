# AI Mail Router

A FastAPI service that queues Polish and English support tickets, selects one of five departments using a local Ollama model and forwards the original message via SMTP. The default stack delivers only to MailHog.

## Run locally

Use Docker with Compose v2 and Make. The first start downloads Qwen 2.5 3B (about 1.9 GB) and builds one Python 3.12 image shared by the API and worker. Copy the example on a fresh checkout if you want to change the defaults.

```sh
cp .env.example .env
make up
```

On Linux, set `OLLAMA_USER` in `.env` to the numeric UID and GID of the owner of the model directory. Use `id -u` and `id -g` to find them. On the first run, `make up` creates the host directories under `.data/`. Choose a free `COMPOSE_SUBNET` if the default overlaps another network.

- [Swagger UI](http://127.0.0.1:8000/api/v1/docs) and [OpenAPI](http://127.0.0.1:8000/openapi.json)
- [MailHog inbox](http://127.0.0.1:8025)
- [Readiness](http://127.0.0.1:8000/health/ready) and [Prometheus metrics](http://127.0.0.1:8000/metrics)

Use `docker compose ps` and `docker compose logs -f worker ollama` to check startup. The API can accept tickets while the model downloads. CPU inference can take minutes on a busy machine. Use `make down` to stop the stack. PostgreSQL data and model weights persist in separate host directories. MailHog keeps its inbox in memory.

## Submit and track a ticket

```sh
curl -i http://127.0.0.1:8000/api/v1/route \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: demo-001' \
  -d '{"email":"jan.nowak@example.com","message":"Nie działa mi komputer"}'
```

**Contract change in 2.0** — the original path and request fields stay the same. A successful POST now returns `202 Accepted` after the database commits. The response includes a `Location` header and a relative status URL. Clients that previously read `recipient` from the POST response should poll the returned URL.

```json
{
  "id": "ef68b2cc-08d4-43c5-bdac-86a017d12e76",
  "status_url": "/api/v1/jobs/ef68b2cc-08d4-43c5-bdac-86a017d12e76"
}
```

Replace the example UUID with the one returned by the API.

```sh
curl http://127.0.0.1:8000/api/v1/jobs/ef68b2cc-08d4-43c5-bdac-86a017d12e76
```

```json
{
  "id": "ef68b2cc-08d4-43c5-bdac-86a017d12e76",
  "state": "sent",
  "attempts": 1,
  "recipient": "help-desk@example.com",
  "fallback": false,
  "error": null
}
```

Check MailHog for the original text, the selected `To` and `Reply-To: jan.nowak@example.com`. With uv installed, `make smoke` verifies a real submission, a duplicate POST, status polling and the resulting MIME message. It expects exactly one matching message among the latest 100 in MailHog. Run it against the isolated local stack.

| HTTP result | Meaning |
| --- | --- |
| 202 | Accepted, or replay of an existing idempotency key and payload |
| 401 | Missing or invalid `X-API-Key` when `API_KEY` is configured |
| 404 | Unknown or expired job |
| 409 | Idempotency key reused with different content |
| 413 / 422 | Over 64 KiB of JSON / invalid request data |
| 429 | Submission rate exceeded for this client IP |
| 503 | Queue full or database unavailable |

Send a plain ASCII email address and 1–4,000 message characters. Whitespace-only bodies, NUL characters, extra fields and control characters in addresses are rejected. Leading and trailing whitespace in valid message text is preserved. Use a unique random `Idempotency-Key` (1–128 printable ASCII characters without spaces) per logical submission. Without it, each POST creates a new job. Replays consume rate quota. Respect `Retry-After` on 429 and 503.

## How delivery works

```mermaid
flowchart LR
    Client -->|POST| API[FastAPI]
    Client -->|GET status| API
    API -->|commit or read| DB[(PostgreSQL)]
    Worker -->|claim, checkpoint, finish| DB
    Worker -->|ticket text only| AI[Pydantic AI + Ollama]
    AI -->|send_email recipient| Worker
    Worker -->|SMTP| MailHog
```

- [Domain](src/mail_router/domain/routing.py) owns the allowed departments and job states. [Application](src/mail_router/application) defines the queue, classifier and mailer contracts and delivery policy. [Adapters](src/mail_router/infrastructure) implement them. [API](src/mail_router/main.py) and [worker](src/mail_router/worker.py) create their dependencies at startup.
- PostgreSQL stores the job, retry schedule, rate windows and idempotency records. This keeps acceptance and queueing in one transaction. Workers claim rows with `FOR UPDATE SKIP LOCKED`. They release the connection before inference and SMTP. An attempt number and an expiring lease prevent a stale classifier from sending a recovered job.
- The model sees escaped ticket text inside `<ticket>`, English instructions, Polish and English examples, and a temperature of zero. It receives no separate sender field. The Pydantic AI `send_email` output tool returns one validated choice. The worker persists that choice and builds the envelope, subject, body, stable `Message-ID` and `Reply-To`. Repeated tool calls cannot directly send mail.
- The allowlist is the enforcement boundary. A malicious message can still bias classification among permitted departments. Invalid output or a missing tool call selects `other@example.com` with `fallback=true`. An explicit choice of that department has `fallback=false`. A model outage is retried and recorded separately.
- A final state of `sent` means SMTP accepted the message. An interrupted or ambiguous handoff becomes `uncertain` for manual reconciliation. See the [operations guide](OPERATIONS.md) for retry, recovery and retention details.

### Models

The default `qwen2.5:3b` uses a local model cache. The [Ollama entrypoint](ollama/entrypoint.sh) waits for the server, pulls missing weights and signals readiness after the selected model exists. To use the original Bielik model, set both values below in `.env` and run `make up` again.

```dotenv
OLLAMA_MODEL=bielik-router
BASE_MODEL=hf.co/speakleash/Bielik-11B-v3.2-Instruct-GGUF:Q4_K_M
```

This creates a local alias with the [compact ChatML template](ollama/bielik-router.modelfile). Allow about 6.7 GB for these additional weights. Leave `BASE_MODEL` unset for standard Ollama models with tool support.

## Development and verification

Install uv and run `uv sync --locked`. The lockfile pins runtime and development dependencies. The regular tests run without Ollama, Docker or an external SMTP relay. SMTP protocol tests create a temporary loopback server.

| Command | What it runs |
| --- | --- |
| `make dev` | Compose with source mounts and Uvicorn reload. Restart the worker after changing its code. |
| `make check` | Lockfile check, Ruff, strict mypy, Compose and shell validation |
| `make test` | Tests that need no external services |
| `make integration` | Full suite with PostgreSQL and a coverage gate. Requires `TEST_DATABASE_URL`. |
| `make smoke` | HTTP through real inference to the MailHog inbox |
| `make evaluate` | Ten labelled classification cases inside the worker, without SMTP |
| `make infra` | Terraform formatting, validation and mocked plans |

To run Python directly on the host, start from a stopped stack. `make deps` starts only PostgreSQL, MailHog and Ollama with loopback ports. Then run `make api` and `make worker` in separate terminals. Defaults match `.env.example`. For a native Ollama server, start only `db mailhog` with the two Compose files below, pull the configured model locally and use the same Python commands.

```sh
docker compose -f docker-compose.yml -f compose.host.yml up --wait db mailhog
TEST_DATABASE_URL=postgresql://router:local-router@127.0.0.1:5432/router make integration
```

Tests create and drop uniquely named databases. Use a local test server with `CREATEDB` privileges. To benchmark a host model, run `uv run python scripts/evaluate.py`. Treat the cases as a small regression set used during prompt tuning. A fallback is counted separately from a correct tool call.

[CI](.github/workflows/ci.yml) runs the full PostgreSQL suite, builds the application image, checks API readiness and tests the [Terraform Kubernetes configuration](infra/terraform/README.md). Live model checks stay manual to avoid downloading model weights on every commit.
