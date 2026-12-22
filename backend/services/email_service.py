"""
Outgoing email. The only smtplib importer.

`EmailSender` is the seam: services take one in their constructor so tests use
an in memory fake and never open a socket.
"""

import logging
import smtplib
from email.message import EmailMessage
from typing import Protocol

from backend.config.settings import SmtpConfig

logger = logging.getLogger(__name__)


class EmailSender(Protocol):
    def send(self, to: list[str], subject: str, text: str, html: str | None = None) -> None: ...


class EmailNotConfiguredError(RuntimeError):
    """SMTP host or from address is missing."""


class SmtpEmailSender:
    def __init__(self, config: SmtpConfig):
        self.config = config

    @property
    def configured(self) -> bool:
        return bool(self.config.host and self.config.from_address)

    def send(self, to: list[str], subject: str, text: str, html: str | None = None) -> None:
        if not self.configured:
            raise EmailNotConfiguredError("SMTP host and from address are required")
        if not to:
            return
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = self.config.from_address
        message["To"] = ", ".join(to)
        message.set_content(text)
        if html:
            message.add_alternative(html, subtype="html")

        with smtplib.SMTP(self.config.host, self.config.port, timeout=self.config.timeout_seconds) as smtp:
            if self.config.use_tls:
                smtp.starttls()
            if self.config.username:
                smtp.login(self.config.username, self.config.password)
            smtp.send_message(message)
        logger.info("Email sent: subject=%r recipients=%d", subject, len(to))


RESEND_URL = "https://api.resend.com/emails"


class ResendEmailSender:
    """Sign up decision emails through Resend's HTTP API (spec 0027). The
    Next.js app sends the other auth emails with the same key."""

    def __init__(self, api_key: str, from_address: str, timeout_seconds: float = 10.0):
        self.api_key = api_key
        self.from_address = from_address
        self.timeout_seconds = timeout_seconds

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.from_address)

    def send(self, to: list[str], subject: str, text: str, html: str | None = None) -> None:
        if not self.configured:
            raise EmailNotConfiguredError("RESEND_API_KEY and EMAIL_FROM are required")
        if not to:
            return
        import httpx

        body = {"from": self.from_address, "to": to, "subject": subject, "text": text}
        if html:
            body["html"] = html
        response = httpx.post(
            RESEND_URL, json=body, timeout=self.timeout_seconds,
            headers={"Authorization": f"Bearer {self.api_key}"},
        )
        # Never log the body or the key: only the status.
        if response.status_code >= 400:
            raise RuntimeError(f"Resend refused the email: HTTP {response.status_code}")
        logger.info("Email sent: subject=%r recipients=%d", subject, len(to))
