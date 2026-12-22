"""Which model and prompt produced a piece of stored content (spec 0017).

An agent wraps one generation step in `collect_provenance()`. While it is
open, `LLMService` notes every successful call with the model that actually
answered, and `load_prompt` notes the prompt files it reads. `result()` then
gives an `AIProvenance`, or None when no LLM call succeeded, so a rule based
fallback is never labelled AI.

    with collect_provenance() as record:
        scenarios = self._generate(...)
    stamp(scenario, "content", record.result())

Outside a collector the notes do nothing. Copies of the context made by
`run_in_context` share the open record, so worker thread calls count too.
"""

from __future__ import annotations

import contextvars
import hashlib
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from backend.models.ai_provenance import AIProvenance


# The model of content an AI wrote where no model is kept, such as accessibility explanations.
UNRECORDED_MODEL = "unrecorded"


def prompt_version(text: str) -> str:
    """The first 8 hex characters of the sha256 of the prompt text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]


class ProvenanceRecord:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._model: str | None = None
        self._role: str | None = None
        self._prompts: list[str] = []

    def note_call(self, role: str | None, model: str) -> None:
        with self._lock:
            self._model, self._role = model, role

    def note_prompt(self, name: str, text: str) -> None:
        entry = f"{name}@{prompt_version(text)}"
        with self._lock:
            if entry not in self._prompts:
                self._prompts.append(entry)

    def result(self) -> AIProvenance | None:
        with self._lock:
            if not self._model:
                return None
            return AIProvenance(model=self._model, role=self._role, prompts=list(self._prompts))


_current: contextvars.ContextVar[ProvenanceRecord | None] = contextvars.ContextVar("ai_provenance", default=None)


@contextmanager
def collect_provenance() -> Iterator[ProvenanceRecord]:
    record = ProvenanceRecord()
    token = _current.set(record)
    try:
        yield record
    finally:
        _current.reset(token)


def note_llm_call(role: str | None, model: str) -> None:
    record = _current.get()
    if record is not None and model:
        record.note_call(role, model)


def note_prompt(name: str, text: str) -> None:
    record = _current.get()
    if record is not None:
        record.note_prompt(name, text)


def provenance_field(key: str, provenance: AIProvenance | None) -> dict[str, AIProvenance]:
    """`{key: provenance}` for a new item, or `{}` when no LLM call succeeded."""
    return {key: provenance} if provenance is not None else {}


def stamp(item, key: str, provenance: AIProvenance | None) -> None:
    """Set the provenance of one field on an item with an `ai_provenance` dict.
    New content replaces any earlier entry, edit fields included. With no
    provenance (no LLM call succeeded) the key is removed, so a rule based
    result never keeps an older AI label."""
    current = dict(getattr(item, "ai_provenance", None) or {})
    if provenance is None:
        current.pop(key, None)
    else:
        current[key] = provenance.model_copy()
    item.ai_provenance = current


def mark_edited(item, key: str, user: str | None) -> None:
    """Record a person's edit of an AI-written field. A field with no AI
    provenance is the person's own content and stays unlabelled."""
    current = dict(getattr(item, "ai_provenance", None) or {})
    entry = current.get(key)
    if entry is None:
        return
    entry = AIProvenance.model_validate(entry)
    current[key] = entry.model_copy(update={
        "edited_by": user or "unknown", "edited_at": datetime.now(timezone.utc),
    })
    item.ai_provenance = current


def note_provenance(provenance: AIProvenance | None) -> None:
    """Note a finished call's model and prompts in the open record, as if it ran
    here. Used when a later call (spec 0027 refinement) wrote the kept content."""
    record = _current.get()
    if record is None or provenance is None:
        return
    record.note_call(provenance.role, provenance.model)
    with record._lock:
        for entry in provenance.prompts:
            if entry not in record._prompts:
                record._prompts.append(entry)
