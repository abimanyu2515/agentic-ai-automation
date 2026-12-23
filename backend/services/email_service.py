"""
Outgoing email. The only smtplib importer.

`EmailSender` is the seam: services take one in their constructor so tests use
an in memory fake and never open a socket. Sign in emails from the Next.js app
arrive through `POST /api/v1/internal/email` (spec 0027), so all mail uses the
same SMTP settings.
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

