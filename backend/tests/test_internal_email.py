"""Internal email route (spec 0027): the Next.js app sends sign in and sign up
emails through the backend's SMTP settings, authenticated with the workspace
secret. Validation keeps a request from becoming a header injection."""
import logging
from types import SimpleNamespace

from fastapi.testclient import TestClient

from backend.config.settings import SmtpConfig
from backend.main import app

client = TestClient(app)
URL = "/api/v1/internal/email"
PAYLOAD = {
    "to": ["pat@example.com"],
    "subject": "Confirm your email address",
    "text": "Confirm with this link: http://localhost:3000/verify?token=secret-token",
}


def test_the_workspace_secret_is_required(webhook_secrets, webhook_headers, monkeypatch):
    assert client.post(URL, json=PAYLOAD).status_code == 401
    bad = {"X-Webhook-Secret": "wrong"}
    assert client.post(URL, json=PAYLOAD, headers=bad).status_code == 401

    monkeypatch.setattr(webhook_secrets, "workspace_secret", "")
    assert client.post(URL, json=PAYLOAD, headers=webhook_headers()).status_code == 503


def test_an_unconfigured_smtp_server_answers_503(webhook_headers, monkeypatch):
    import backend.main as main_module

    monkeypatch.setattr(
        main_module, "get_settings",
        lambda: SimpleNamespace(notifications=SimpleNamespace(smtp=SmtpConfig())),
    )
    response = client.post(URL, json=PAYLOAD, headers=webhook_headers())
    assert response.status_code == 503
    assert response.json()["detail"] == "Email is not configured"


def test_a_configured_server_sends_through_the_smtp_sender(webhook_headers, monkeypatch):
    import backend.main as main_module

    sent = []

    class FakeSender:
        def __init__(self, config):
            self.config = config

        @property
        def configured(self):
            return True

        def send(self, to, subject, text, html=None):
            sent.append((to, subject, text))

    config = SmtpConfig(host="smtp.example.com", from_address="qa@example.com")
    monkeypatch.setattr(main_module, "SmtpEmailSender", FakeSender)
    monkeypatch.setattr(
        main_module, "get_settings",
        lambda: SimpleNamespace(notifications=SimpleNamespace(smtp=config)),
    )
    response = client.post(URL, json=PAYLOAD, headers=webhook_headers())
    assert response.status_code == 200
    assert response.json() == {"status": "sent"}
    assert sent == [(["pat@example.com"], "Confirm your email address", PAYLOAD["text"])]


def test_a_failed_send_returns_502_without_leaking_the_request(webhook_headers, monkeypatch, caplog):
    import backend.main as main_module

    class FailingSender:
        def __init__(self, config):
            pass

        configured = True

        def send(self, to, subject, text, html=None):
            raise RuntimeError(f"smtp rejected {to} with {text}")

    config = SmtpConfig(host="smtp.example.com", from_address="qa@example.com")
    monkeypatch.setattr(main_module, "SmtpEmailSender", FailingSender)
    monkeypatch.setattr(
        main_module, "get_settings",
        lambda: SimpleNamespace(notifications=SimpleNamespace(smtp=config)),
    )
    with caplog.at_level(logging.WARNING, logger="backend.main"):
        response = client.post(URL, json=PAYLOAD, headers=webhook_headers())
    assert response.status_code == 502
    assert response.json()["detail"] == "Email could not be sent"
    logged = " ".join(record.getMessage() for record in caplog.records)
    assert "RuntimeError" in logged
    assert "pat@example.com" not in logged
    assert "secret-token" not in logged
    assert "smtp rejected" not in logged


def test_invalid_recipients_subjects_and_text_are_refused(webhook_headers):
    headers = webhook_headers()
    bad_bodies = [
        {**PAYLOAD, "to": []},
        {**PAYLOAD, "to": ["not-an-email"]},
        {**PAYLOAD, "to": ["pat@example.com\r\nBcc: evil@example.com"]},
        {**PAYLOAD, "to": ["pat@example.com", "evil"]},
        {**PAYLOAD, "subject": "Confirm\r\nBcc: evil@example.com"},
        {**PAYLOAD, "text": "   "},
        {**PAYLOAD, "subject": ""},
    ]
    for body in bad_bodies:
        response = client.post(URL, json=body, headers=headers)
        assert response.status_code == 422, body
