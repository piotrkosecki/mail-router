import asyncio
from dataclasses import replace

import pytest
from pydantic import ValidationError

from mail_router.application.ports import MailFailure
from mail_router.config import Settings
from mail_router.domain.routing import Department, Failure, Message
from mail_router.infrastructure.smtp import SmtpMailer, build_message


def test_headers_and_stable_message_id(job):
    mail = build_message(job, Department.HELP_DESK, "router@example.com")
    assert mail["To"] == Department.HELP_DESK
    assert mail["From"] == "router@example.com"
    assert mail["Reply-To"] == job.message.email
    assert mail["Message-ID"] == f"<{job.id}@example.com>"
    assert mail.get_content().strip() == job.message.body
    assert not mail["Bcc"]


@pytest.mark.parametrize(
    "bad",
    [
        "alice@example.com\r\nBcc: other@example.com",
        "x@example.com\t",
        "alice@ex.org,bob@ex.org",
    ],
)
def test_header_injection_blocked_even_outside_api(job, bad):
    with pytest.raises(ValueError):
        build_message(
            replace(job, message=Message(bad, "Body")), Department.IT, "router@example.com"
        )
    with pytest.raises(ValidationError):
        Settings(_env_file=None, mail_from=bad)


def test_no_cleartext_credentials():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, smtp_username="user", smtp_password="abc", smtp_starttls=False)


class TestRelay:
    response: int

    async def handle(self, reader, writer):
        writer.write(b"220 relay ready\r\n")
        while line := await reader.readline():
            if line.upper().startswith(b"RCPT"):
                if not self.response:
                    break
                writer.write(f"{self.response} rejected\r\n".encode())
            else:
                writer.write(b"250 OK\r\n")
            await writer.drain()
        writer.close()
        await writer.wait_closed()


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        (450, Failure.SMTP),
        (550, Failure.REJECTED),
        (0, Failure.UNKNOWN),
    ],
)
async def test_real_smtp_protocol_failure(job, code, reason):
    relay = TestRelay()
    relay.response = code
    async with await asyncio.start_server(relay.handle, "127.0.0.1", 0) as server:
        settings = Settings(
            _env_file=None,
            smtp_host="127.0.0.1",
            smtp_port=server.sockets[0].getsockname()[1],
            smtp_timeout=2,
        )
        with pytest.raises(MailFailure) as error:
            await SmtpMailer(settings).send(job, Department.HR)
        assert error.value.reason == reason
