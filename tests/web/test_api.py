from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from mail_router.application.ports import Busy, DuplicateKey, Inbox, RateLimited, Unavailable
from mail_router.config import Settings
from mail_router.domain.routing import Department, State, Status
from mail_router.main import create_app


@pytest.fixture
def inbox():
    store = AsyncMock(spec=Inbox)
    store.submit.return_value = uuid4()
    return store


@pytest.fixture
def client(inbox):
    with TestClient(create_app(Settings(_env_file=None, api_key=None), inbox)) as http:
        yield http


@pytest.fixture
def payload(message):
    return {"email": message.email, "message": message.body}


def test_async_contract(client, payload, inbox, message):
    response = client.post("/api/v1/route", json=payload, headers={"Idempotency-Key": "abc"})
    assert response.status_code == 202
    job_id = inbox.submit.return_value
    location = f"/api/v1/jobs/{job_id}"
    assert response.headers["location"] == location
    assert response.json() == {"id": str(job_id), "status_url": location}
    inbox.submit.assert_awaited_once_with(message, "abc", "testclient")
    inbox.get.return_value = Status(job_id, State.SENT, 1, Department.HELP_DESK)
    result = client.get(location)
    assert result.json()["recipient"] == Department.HELP_DESK.value
    assert result.headers["cache-control"] == "no-store"
    assert message.email not in result.text
    assert message.body not in result.text


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("email", "x"),
        ("email", 123),
        ("email", "ab@example.com\r\nBcc: other@example.com"),
        ("email", "Name <user@example.com>"),
        ("message", ""),
        ("message", "\n \t\u00a0"),
        ("message", "x" * 4001),
        ("message", "\x00"),
        ("recipient", "bad@example.com"),
    ],
)
def test_bad_input_never_reaches_queue(field, value, client, payload, inbox):
    response = client.post("/api/v1/route", json={**payload, field: value})
    assert response.status_code == 422
    assert "example.com" not in response.text
    inbox.submit.assert_not_called()


def test_preserves_whitespace_at_boundary(client, payload, inbox):
    payload["message"] = " " + "x" * 3998 + "\n"
    assert client.post("/api/v1/route", json=payload).status_code == 202
    assert inbox.submit.await_args.args[0].body == payload["message"]


@pytest.mark.parametrize(
    ("exc", "code", "retry"),
    [
        (DuplicateKey(), 409, None),
        (Busy(), 503, "10"),
        (RateLimited(8), 429, "8"),
        (Unavailable("private database error"), 503, "5"),
    ],
)
def test_submission_errors(exc, code, retry, client, inbox, payload):
    inbox.submit.side_effect = exc
    response = client.post("/api/v1/route", json=payload)
    assert response.status_code == code
    assert response.headers.get("retry-after") == retry
    assert "private" not in response.text


def test_unknown_job(client, inbox):
    inbox.get.return_value = None
    assert client.get(f"/api/v1/jobs/{uuid4()}").status_code == 404


def test_docs_and_probe_independence(client, inbox):
    assert "swagger-ui" in client.get("/api/v1/docs").text
    spec = client.get("/openapi.json").json()
    assert "202" in spec["paths"]["/api/v1/route"]["post"]["responses"]
    inbox.ping.side_effect = Unavailable
    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 503


def test_auth_covers_status_and_metrics(inbox, payload):
    settings = Settings(_env_file=None, api_key="test-key")
    with TestClient(create_app(settings, inbox)) as http:
        assert http.post("/api/v1/route", json=payload).status_code == 401
        assert http.get("/metrics").status_code == 401
        assert http.get(f"/api/v1/jobs/{uuid4()}").status_code == 401
        assert http.get("/health/live").status_code == 200
        http.headers.update({"X-API-Key": "test-key"})
        assert http.post("/api/v1/route", json=payload).status_code == 202
        inbox.statistics.return_value = dict.fromkeys(
            [*State, "fallback", "oldest_queued_seconds"], 0
        )
        assert 'mail_router_jobs{state="queued"} 0' in http.get("/metrics").text


def test_limits_bytes_before_decoding_json(client, inbox):
    result = client.post(
        "/api/v1/route",
        content=iter([b" " * 33000, b" " * 33000]),
        headers={"Content-Type": "application/json"},
    )
    assert result.status_code == 413
    inbox.submit.assert_not_awaited()
