import asyncio
from types import SimpleNamespace

from fastapi.testclient import TestClient

import agent as agent_module
import app as app_module
import mailer
from agent import MailContext, send_email
from mailer import send_mail

client = TestClient(app_module.app)
payload = {"email": "jan.nowak@example.com", "message": "Nie działa mi komputer"}


def test_send_mail_sets_to_and_reply_to(monkeypatch):
    sent = []

    class FakeSMTP:
        def __init__(self, host, port):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def send_message(self, message):
            sent.append(message)

    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    send_mail("help-desk@example.com", "jan.nowak@example.com", "Nie działa mi komputer")

    assert len(sent) == 1
    mail = sent[0]
    assert mail["To"] == "help-desk@example.com"
    assert mail["Reply-To"] == "jan.nowak@example.com"
    assert mail.get_content().strip() == "Nie działa mi komputer"


def test_send_email_tool_sends_once(monkeypatch):
    calls = []
    monkeypatch.setattr(agent_module, "send_mail", lambda **kwargs: calls.append(kwargs))
    ctx = SimpleNamespace(
        deps=MailContext(sender="jan.nowak@example.com", message="Nie działa mi komputer")
    )

    first = asyncio.run(send_email(ctx, "help-desk@example.com"))
    second = asyncio.run(send_email(ctx, "it@example.com"))

    assert first == "Wysłano."
    assert second == "Wiadomość została już wysłana."
    assert calls == [
        {
            "recipient": "help-desk@example.com",
            "sender": "jan.nowak@example.com",
            "message": "Nie działa mi komputer",
        }
    ]


def test_route_message_uses_agent_and_returns_recipient(monkeypatch):
    class FakeAgent:
        async def run(self, prompt, deps=None):
            assert "jan.nowak@example.com" in prompt
            assert "Nie działa mi komputer" in prompt
            deps.recipient = "help-desk@example.com"

    monkeypatch.setattr(agent_module, "agent", FakeAgent())

    recipient = asyncio.run(
        agent_module.route_message("jan.nowak@example.com", "Nie działa mi komputer")
    )

    assert recipient == "help-desk@example.com"


def test_route_endpoint_returns_recipient(monkeypatch):
    async def fake_route(email, message):
        assert email == payload["email"]
        assert message == payload["message"]
        return "help-desk@example.com"

    monkeypatch.setattr(app_module, "route_message", fake_route)
    response = client.post("/api/v1/route", json=payload)

    assert response.status_code == 200
    assert response.json() == {"recipient": "help-desk@example.com"}


def test_route_endpoint_returns_502_without_tool_call(monkeypatch):
    async def fake_route(email, message):
        return None

    monkeypatch.setattr(app_module, "route_message", fake_route)
    response = client.post("/api/v1/route", json=payload)

    assert response.status_code == 502
    assert "send_email" in response.json()["detail"]


def test_route_endpoint_validates_email():
    response = client.post(
        "/api/v1/route",
        json={"email": "not-an-email", "message": "Nie działa mi komputer"},
    )

    assert response.status_code == 422


def test_swagger_docs_are_available():
    response = client.get("/api/v1/docs")

    assert response.status_code == 200
    assert "swagger-ui" in response.text
