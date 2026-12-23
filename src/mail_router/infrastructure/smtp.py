import asyncio
from email.message import EmailMessage
from email.utils import formatdate

from aiosmtplib import SMTP
from aiosmtplib.errors import SMTPException, SMTPRecipientsRefused, SMTPResponseException

from mail_router.application.ports import MailFailure
from mail_router.config import Settings
from mail_router.domain.routing import Department, Failure, Job, check_address


def build_message(job: Job, recipient: Department, sender: str) -> EmailMessage:
    mail = EmailMessage()
    mail["From"] = check_address(sender)
    mail["To"] = check_address(recipient.value)
    mail["Reply-To"] = check_address(job.message.email)
    mail["Subject"] = f"New support ticket for {recipient.value}"
    mail["Message-ID"] = f"<{job.id}@{sender.rsplit('@', 1)[1]}>"
    mail["Date"] = formatdate(usegmt=True)
    mail.set_content(job.message.body, cte="quoted-printable")
    return mail


def response_failure(code: int) -> MailFailure:
    return MailFailure(Failure.SMTP if 400 <= code < 500 else Failure.REJECTED)


class SmtpMailer:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def send(self, job: Job, recipient: Department) -> None:
        settings = self.settings
        mail = build_message(job, recipient, settings.mail_from)
        client = SMTP(
            hostname=settings.smtp_host,
            port=settings.smtp_port,
            timeout=settings.smtp_timeout,
            start_tls=settings.smtp_starttls,
            username=settings.smtp_username,
            password=settings.smtp_password.get_secret_value() if settings.smtp_password else None,
        )
        connected = False
        try:
            async with asyncio.timeout(settings.smtp_timeout):
                await client.connect()
                connected = True
                await client.send_message(mail)
        except SMTPRecipientsRefused as exc:
            raise response_failure(exc.recipients[0].code) from exc
        except SMTPResponseException as exc:
            raise response_failure(exc.code) from exc
        except (SMTPException, OSError) as exc:
            # A disconnect after submission can mean the server accepted the message.
            raise MailFailure(Failure.UNKNOWN if connected else Failure.SMTP) from exc
        finally:
            client.close()
