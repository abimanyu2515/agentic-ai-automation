# Verify: LLM guardrails · spec 0016 · 2026-12-05

## Commands
- [x] `pytest -q backend/tests/test_llm_guardrails.py` passes. → AC-1 to AC-7
- [x] `pytest -q backend/tests/test_llm_service.py backend/tests/test_llm_roles.py backend/tests/test_graph.py` passes with the guard in place. → AC-1
- [x] `pytest -q` is green.

## Dry run on stored data
Read only, on the PostgreSQL data (51 projects, 27 test cases), before the guard was wired in.

- [x] No false matches for phone numbers, IP addresses or IBANs in requirements, scenarios, test cases, scripts and execution errors. → AC-2
- [x] The matches were test account emails (adactin.com, saucedemo.com, saucelabs.com), test card numbers, and a vault value inside test data and one script. These are masked and restored, so stored results are unchanged. → AC-2, AC-3

## Fake provider
A local OpenAI compatible endpoint that records every request, called through real litellm over HTTP.

- [x] `generate`, `structured_generate` and `stream_chat` with an email, a phone number and a vault password: the endpoint saw only `<EMAIL_1>`, `<PHONE_1>` and `<SECRET_1>`, and every answer came back with the real values. → AC-1, AC-3

## UI / manual
- [x] With LangSmith tracing on, run scenario generation from a requirement that holds an email. The agent spans and LLM runs show placeholders and `llm_guard` counts. → AC-4, AC-6
- [x] Ask the chat assistant about a test case whose test data holds a test account email. The reply and any tool call use the real address. → AC-3
