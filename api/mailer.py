import os
import smtplib
from email.message import EmailMessage

SMTP_HOST = os.getenv("SMTP_HOST", "mailhog")
SMTP_PORT = int(os.getenv("SMTP_PORT", "1025"))
MAIL_FROM = os.getenv("MAIL_FROM", "router@example.com")


def send_mail(recipient: str, sender: str, message: str) -> None:
    mail = EmailMessage()
    mail["From"] = MAIL_FROM
    mail["To"] = recipient
    mail["Reply-To"] = sender
    mail["Subject"] = f"Nowe zgłoszenie: {recipient}"
    mail.set_content(message)

    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as smtp:
        smtp.send_message(mail)
