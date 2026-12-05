# 0016. LLM guardrails: personal data stays on the server

**Date**: 2026-12-05
**Status**: Implemented

## Summary

Requirements, Jira stories, page text, test data and error logs went to the LLM provider as they were, and to LangSmith when tracing was on. This spec adds one guard to `LLMService`, which every LLM call goes through. It replaces personal data with placeholders before a prompt leaves the server and puts the real values back in the answer.

## Requirements

**Acceptance criteria**:
- **AC-1 (one place).** Every call of `LLMService` (`generate`, `structured_generate`, `stream_chat`, with or without a role) goes through `backend/services/llm_guardrails.py`.
- **AC-2 (what is masked).** Email addresses, phone numbers, card numbers (Luhn), IBANs (mod 97), public IP addresses, and the vault username and password of the current project. Reserved test domains (`example.com` and similar), private IP ranges, and the project's own target host stay readable.
- **AC-3 (reversible).** The same value gets the same placeholder within a call, for example `<EMAIL_1>`. Placeholders in the answer, in streamed chat text and in tool call arguments are replaced by the real values, vault values included. The provider and LangSmith never see them.
- **AC-4 (LangSmith).** The per call trace and the agent spans of the graph receive placeholders only.
- **AC-5 (input checks).** Invisible characters that can hide instructions are removed from outgoing text. A prompt over `max_prompt_chars` is refused before it is sent.
- **AC-6 (record).** A call that masked something logs the counts per type, and the trace metadata holds them. No value is logged.
- **AC-7 (settings).** `guardrails.pii_masking` is on by default. `LLM_PII_MASKING`, `LLM_MAX_PROMPT_CHARS` and `LLM_PII_ALLOWED_EMAIL_DOMAINS` override the YAML. With masking off, the input checks still apply.

## Data

No migration. Stored data is unchanged.

## Out of scope

- Person names, postal addresses and other free text.
- Screenshots sent for visual triage.
- Documents uploaded to RAGFlow, and data sent to Jira.
- Checks on what the LLM writes (spec for transparency, step 4).
