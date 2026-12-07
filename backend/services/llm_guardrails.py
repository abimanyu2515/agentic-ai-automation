"""
Guardrails for every LLM call (spec 0016).

`LLMService` makes one `PromptGuard` per call. `protect` replaces personal data
in the outgoing messages with placeholders such as `<EMAIL_1>`, removes
invisible characters, and refuses a prompt that is too large. `restore` and
`restore_json` put the real values back in the answer, vault values (`<SECRET_n>`)
included: the provider and LangSmith never see them, and a regenerated script or
dataset that holds one keeps working.

`mask_for_trace` is the one-way version for LangSmith spans. Nothing in this
module logs or returns a masked value; `summary` holds counts only.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import re
import threading
import time
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

PLACEHOLDER_NOTICE = (
    "Values like <EMAIL_1> stand for real values. Copy them exactly as written."
)
TYPES = ("SECRET", "EMAIL", "IBAN", "CARD", "IP", "PHONE")
_PLACEHOLDER = re.compile(r"<(SECRET|EMAIL|IBAN|CARD|IP|PHONE)_(\d+)>")
# A partial placeholder at the end of a streamed chunk, such as "<EMA" or "<EMAIL_1".
_PARTIAL_PLACEHOLDER = re.compile(r"<[A-Z]{0,6}(?:_\d{0,6})?$")

# Unicode tag characters, bidi controls, zero width space, word joiner and BOM can
# hide instructions from a reader. ZWJ and ZWNJ stay: emoji and some scripts need them.
_INVISIBLE = re.compile("[\U000E0000-\U000E007F‪-‮⁦-⁩​⁠﻿]")

_EMAIL = re.compile(r"(?<![\w.+%-])[A-Za-z0-9._%+-]+@((?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,})(?![\w-])")
_RESERVED_DOMAINS = ("example.com", "example.org", "example.net")
_RESERVED_SUFFIXES = (".example", ".test", ".invalid", ".localhost")

_IBAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?(?![A-Za-z0-9])")
_CARD = re.compile(r"(?<![\w.,-])\d(?:[ -]?\d){12,18}(?![\w.,-]?\d)")
_IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?!\.?\d)")
_IPV6 = re.compile(r"(?<![\w:])(?=[0-9A-Fa-f:]*:[0-9A-Fa-f]*:)[0-9A-Fa-f:]{3,39}(?![\w:])")
_PHONE = re.compile(
    r"(?<![\w+.-])(?:"
    r"\+\d{8,15}"
    # Grouped: +44 7911 123456, +33 6 12 34 56 78, +49 30 1234567, (555) 123-4567.
    # After a country code the first group may be one digit.
    r"|(?:\+\d{1,3}[ .-]?(?:\(\d{1,4}\)[ .-]?)?\d{1,5}|(?:\(\d{1,4}\)[ .-]?)?\d{2,5})(?:[ .-]\d{2,8}){1,5}"
    # No separators: 9876543210, 07911123456. A 10 digit Unix time starts with 1.
    r"|0?[6-9]\d{9}|0\d{10}"
    r")(?![\w-]|\.\d)"
)
_DOTTED_QUAD = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")
_DATE_LIKE = re.compile(r"^(\d{4})[ .-](\d{1,2})[ .-](\d{1,2})|^(\d{1,2})[ .-](\d{1,2})[ .-](\d{4})")

# Vault values shorter than this are not masked: a username such as "admin" is
# an ordinary word in test text, and masking it would change the prompts' meaning.
MIN_SECRET_LENGTH = 6
_PROJECT_CACHE_SECONDS = 60.0
_project_cache: dict[str, tuple[float, list[str], set[str]]] = {}
_project_cache_lock = threading.Lock()


class LLMInputRejected(Exception):
    """Raised by `protect` for a prompt the guard refuses to send.
    `llm.py` turns it into an `LLMServiceError`."""


def _settings():
    from backend.config.settings import get_settings

    return get_settings().guardrails


def _luhn(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def _iban_valid(candidate: str) -> bool:
    iban = candidate.replace(" ", "")
    if not 15 <= len(iban) <= 34:
        return False
    rearranged = iban[4:] + iban[:4]
    try:
        number = int("".join(str(int(char, 36)) for char in rearranged))
    except ValueError:
        return False
    return number % 97 == 1


def _public_ip(candidate: str, keep_hosts: set[str]) -> bool:
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError:
        return False
    return address.is_global and candidate not in keep_hosts


def _project_values(project_id) -> tuple[list[str], set[str]]:
    """The vault username and password, and the target host, of a project.
    Cached briefly, because one workflow step makes many calls. Never raises."""
    if not project_id:
        return [], set()
    key = str(project_id)
    now = time.monotonic()
    with _project_cache_lock:
        cached = _project_cache.get(key)
        if cached and now - cached[0] < _PROJECT_CACHE_SECONDS:
            return cached[1], cached[2]
    secrets: list[str] = []
    hosts: set[str] = set()
    try:
        from backend.services.vault_service import VaultService

        secrets = [
            value for value in (str(v).strip() for v in VaultService().get_credentials(key) if v)
            if len(value) >= MIN_SECRET_LENGTH
        ]
    except Exception:
        logger.warning("LLM guard could not read the vault: project_id=%s", key)
    try:
        from uuid import UUID

        from backend.repository.project_repository import get_project_repository

        project = get_project_repository().get_project(UUID(key))
        host = urlparse(getattr(project, "target_url", None) or "").hostname
        if host:
            hosts.add(host)
    except Exception:
        logger.debug("LLM guard could not read the project: project_id=%s", key, exc_info=True)
    secrets.sort(key=len, reverse=True)
    with _project_cache_lock:
        _project_cache[key] = (now, secrets, hosts)
    return secrets, hosts


def clear_project_cache() -> None:
    with _project_cache_lock:
        _project_cache.clear()


class PromptGuard:
    """One LLM call's masking. The same value always gets the same placeholder."""

    def __init__(
        self,
        *,
        masking: bool | None = None,
        max_prompt_chars: int | None = None,
        allowed_email_domains: list[str] | None = None,
        project_id=None,
        secrets: list[str] | None = None,
        keep_hosts: set[str] | None = None,
    ):
        settings = _settings()
        self.masking = settings.pii_masking if masking is None else masking
        self.max_prompt_chars = settings.max_prompt_chars if max_prompt_chars is None else max_prompt_chars
        domains = settings.allowed_email_domains if allowed_email_domains is None else allowed_email_domains
        self.allowed_email_domains = {d.strip().lower().lstrip("@.") for d in domains if d and d.strip()}
        if self.masking and (secrets is None or keep_hosts is None):
            if project_id is None:
                from backend.services.llm_context import current_llm_context

                project_id = current_llm_context().get("project_id")
            project_secrets, project_hosts = _project_values(project_id)
            secrets = project_secrets if secrets is None else secrets
            keep_hosts = project_hosts if keep_hosts is None else keep_hosts
        self._secrets = [re.compile(r"(?<![\w])" + re.escape(s) + r"(?![\w])") for s in (secrets or [])]
        self._keep_hosts = {h.lower() for h in (keep_hosts or set())}
        self._by_value: dict[tuple[str, str], str] = {}
        self._restore: dict[str, str] = {}
        self._next = dict.fromkeys(TYPES, 1)
        self.counts = dict.fromkeys(TYPES, 0)
        self.stripped = 0

    # ------------------------------------------------------------ outgoing

    def protect(self, messages: list[dict]) -> list[dict]:
        """A masked copy of the messages, with the placeholder notice when
        anything was masked. Raises LLMInputRejected for a prompt over the cap."""
        self._skip_existing(messages)
        protected = [self._protect_message(message) for message in messages]
        size = sum(len(text) for message in protected for text in _texts(message))
        if self.max_prompt_chars and size > self.max_prompt_chars:
            raise LLMInputRejected(
                f"The prompt has {size} characters, more than the limit of {self.max_prompt_chars}"
            )
        if self.masked_any:
            protected = _with_notice(protected)
        return protected

    def mask_text(self, text: str) -> str:
        if not isinstance(text, str) or not text:
            return text
        cleaned, removed = _INVISIBLE.subn("", text)
        self.stripped += removed
        if not self.masking:
            return cleaned
        for pattern in self._secrets:
            cleaned = pattern.sub(lambda m: self._placeholder("SECRET", m.group(0)), cleaned)
        cleaned = _EMAIL.sub(self._email, cleaned)
        cleaned = _IBAN.sub(lambda m: self._if(m, "IBAN", _iban_valid(m.group(0))), cleaned)
        cleaned = _CARD.sub(lambda m: self._if(m, "CARD", self._card(m.group(0))), cleaned)
        cleaned = _IPV4.sub(lambda m: self._if(m, "IP", _public_ip(m.group(0), self._keep_hosts)), cleaned)
        cleaned = _IPV6.sub(lambda m: self._if(m, "IP", _public_ip(m.group(0), self._keep_hosts)), cleaned)
        cleaned = _PHONE.sub(lambda m: self._if(m, "PHONE", self._phone(m.group(0))), cleaned)
        return cleaned

    @property
    def masked_any(self) -> bool:
        return any(self.counts.values())

    def summary(self) -> dict:
        """Counts only, never values."""
        return {"masked": {k: v for k, v in self.counts.items() if v}, "stripped": self.stripped}

    # ------------------------------------------------------------ incoming

    def restore(self, text):
        if not isinstance(text, str) or not self._restore:
            return text
        return _PLACEHOLDER.sub(lambda m: self._restore.get(m.group(0), m.group(0)), text)

    def restore_json(self, text):
        """For JSON text: each value is put back JSON escaped, inside the string it sits in."""
        if not isinstance(text, str) or not self._restore:
            return text
        return _PLACEHOLDER.sub(
            lambda m: json.dumps(self._restore[m.group(0)])[1:-1] if m.group(0) in self._restore else m.group(0),
            text,
        )

    def stream_restorer(self) -> "StreamRestorer":
        return StreamRestorer(self)

    # ------------------------------------------------------------ internals

    def _protect_message(self, message: dict) -> dict:
        copy = dict(message)
        content = copy.get("content")
        if isinstance(content, str):
            copy["content"] = self.mask_text(content)
        elif isinstance(content, list):
            parts = []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    part = {**part, "text": self.mask_text(part.get("text"))}
                parts.append(part)
            copy["content"] = parts
        if copy.get("tool_calls"):
            copy["tool_calls"] = [self._protect_tool_call(call) for call in copy["tool_calls"]]
        return copy

    def _protect_tool_call(self, call):
        if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
            return call
        function = dict(call["function"])
        function["arguments"] = self.mask_text(function.get("arguments"))
        return {**call, "function": function}

    def _skip_existing(self, messages: list[dict]) -> None:
        """A prompt that already holds `<EMAIL_3>` gets new placeholders from 4 on,
        so restoring never changes text this guard did not mask."""
        for message in messages:
            for text in _texts(message):
                for kind, number in _PLACEHOLDER.findall(text):
                    self._next[kind] = max(self._next[kind], int(number) + 1)

    def _placeholder(self, kind: str, value: str) -> str:
        self.counts[kind] += 1
        key = (kind, value)
        if key not in self._by_value:
            placeholder = f"<{kind}_{self._next[kind]}>"
            self._next[kind] += 1
            self._by_value[key] = placeholder
            self._restore[placeholder] = value
        return self._by_value[key]

    def _if(self, match: re.Match, kind: str, condition: bool) -> str:
        return self._placeholder(kind, match.group(0)) if condition else match.group(0)

    def _email(self, match: re.Match) -> str:
        domain = match.group(1).lower()
        keep = (
            domain in _RESERVED_DOMAINS
            or domain.endswith(_RESERVED_SUFFIXES)
            or any(domain.endswith("." + reserved) for reserved in _RESERVED_DOMAINS)
            or any(domain == allowed or domain.endswith("." + allowed) for allowed in self.allowed_email_domains)
        )
        return match.group(0) if keep else self._placeholder("EMAIL", match.group(0))

    @staticmethod
    def _card(candidate: str) -> bool:
        digits = re.sub(r"\D", "", candidate)
        return 13 <= len(digits) <= 19 and len(set(digits)) > 1 and _luhn(digits)

    @staticmethod
    def _phone(candidate: str) -> bool:
        digits = re.sub(r"\D", "", candidate)
        if not 9 <= len(digits) <= 15 or len(set(digits)) == 1:
            return False
        if not candidate.startswith("+") and not 10 <= len(digits) <= 11:
            # A national number has 10 or 11 digits. Longer runs of grouped
            # numbers, such as "30000 60000 90000", are values, not phones.
            return False
        if _DOTTED_QUAD.match(candidate):
            # An IPv4 address the IP check left readable (private, or the target host).
            return False
        return not _looks_like_date(candidate.lstrip("+"))


def _looks_like_date(text: str) -> bool:
    """A date such as 2026-12-05 or 05.12.2026 at the start, with real day, month and year values."""
    match = _DATE_LIKE.match(text)
    if not match:
        return False
    if match.group(1):
        year, month, day = (int(g) for g in match.group(1, 2, 3))
        return 1900 <= year <= 2100 and 1 <= month <= 12 and 1 <= day <= 31
    first, second, year = (int(g) for g in match.group(4, 5, 6))
    return 1900 <= year <= 2100 and 1 <= min(first, second) <= 12 and max(first, second) <= 31


class StreamRestorer:
    """Puts real values back into streamed text. A placeholder cut in two at a
    chunk boundary is held back until the next chunk completes it."""

    def __init__(self, guard: PromptGuard):
        self.guard = guard
        self._pending = ""

    def feed(self, text: str) -> str:
        text = self._pending + (text or "")
        partial = _PARTIAL_PLACEHOLDER.search(text[-14:]) if "<" in text[-14:] else None
        if partial:
            cut = len(text) - (len(text[-14:]) - partial.start())
            text, self._pending = text[:cut], text[cut:]
        else:
            self._pending = ""
        return self.guard.restore(text)

    def flush(self) -> str:
        text, self._pending = self._pending, ""
        return self.guard.restore(text)


def _texts(message: dict):
    content = message.get("content")
    if isinstance(content, str):
        yield content
    elif isinstance(content, list):
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                yield part["text"]
    for call in message.get("tool_calls") or []:
        if isinstance(call, dict) and isinstance(call.get("function"), dict):
            arguments = call["function"].get("arguments")
            if isinstance(arguments, str):
                yield arguments


def _with_notice(messages: list[dict]) -> list[dict]:
    for index, message in enumerate(messages):
        if message.get("role") == "system" and isinstance(message.get("content"), str):
            updated = dict(message)
            updated["content"] = f"{message['content']}\n\n{PLACEHOLDER_NOTICE}"
            return [*messages[:index], updated, *messages[index + 1:]]
    return [{"role": "system", "content": PLACEHOLDER_NOTICE}, *messages]


def mask_for_trace(value: Any) -> Any:
    """A copy of span inputs or outputs for LangSmith, with personal data masked
    for good. Never raises: a value it cannot read is replaced, not sent as is."""
    try:
        guard = PromptGuard()
        return _walk(value, guard)
    except Exception:
        logger.warning("LLM guard could not mask trace data; the data was not sent", exc_info=True)
        return {"unavailable": "trace data could not be masked"}


def _walk(value: Any, guard: PromptGuard) -> Any:
    if isinstance(value, str):
        return guard.mask_text(value)
    if hasattr(value, "model_dump"):
        return _walk(value.model_dump(mode="json"), guard)
    if isinstance(value, dict):
        return {key: _walk(item, guard) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_walk(item, guard) for item in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return guard.mask_text(str(value))
