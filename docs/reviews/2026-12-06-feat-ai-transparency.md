# Review, feat/ai-transparency (spec 0018 compliance documents), 2026-12-06

**Reviewed by**: Sonnet 5.5 (author on a different session)
**Scope**: 13 files, uncommitted
**Verdict**: Changes requested

## Summary
Adds `docs/compliance/` (six documents), a drift test that parses their tables against code and shipped config, a `DEFECT_CACHE_TTL_SECONDS` constant, and removes a stray debug script. The test passes (8 passed) and matches the spec closely. Retention values, constants, table names, agent rows, and the LLM provider list check out against the code. The headline issue is that the documents state the masking guarantee more strongly than the code delivers, which is a false statement in a compliance document.

## Major
### 🟠 Documents overstate PII masking, `docs/compliance/providers.md:5`, `docs/compliance/data-flow.md` (masking paragraph and "Masked" column), `docs/compliance/system-description.md` (Guardrails)
**Problem**: The documents say email addresses are replaced with placeholders and public IP addresses are masked. In `backend/services/llm_guardrails.py` (`_email`, around line 291) emails on `example.com`, reserved test domains, and any domain in `guardrails.allowed_email_domains` are deliberately kept. `_public_ip` (line 99) keeps IPs that are the project's own target host (`keep_hosts`). Masking can also be switched off (`pii_masking`). None of these exceptions is mentioned.
**Why it matters**: A reviewer relying on "emails are masked" would be misled. The allowed-domain list is a deployment setting that can send real staff emails to the provider and LangSmith.
**Suggested fix**: State the exceptions (reserved domains, the allowed-domain setting, the project's own host) and that masking is a setting that can be off, in providers.md and data-flow.md.

## Minor
### 🟡 Healing digest queue is missing from retention and gaps, `docs/compliance/retention.md`
`backend/database/healing_digest_store.json` (`healing_digest_repository.py`) holds recipient email addresses and a full report. It appears in neither Retention nor Gaps. I did not confirm whether entries are deleted after sending. Either add a row (with a limit or in Gaps) or state it is removed on send. The spec says completeness of stores is "checked by review", so this is that review.

### 🟡 Data flow name check is weak, `backend/tests/test_compliance_docs.py:210`
The case-insensitive substring match means "Jira" is satisfied by the "Jira stories and issues" input node and "LangSmith"/"SMTP email" by any mention. A removed outbound node stays "named". Acceptable per spec AC-4 (diagram shape is reviewed by a person), but it gives less protection than the README implies. Consider matching only within the Mermaid block, or noting the limit in the README "test cannot see" list.

### 🟡 Graph node test breaks with a raw TypeError on a new `build_graph` parameter, `backend/tests/test_compliance_docs.py:293`
`agent_params` is a hard-coded tuple. A new optional parameter is simply left at its default (a real agent), which may build real services, and a renamed parameter fails with an unclear TypeError rather than a message naming the doc (AC-12). Derive the names from `inspect.signature(build_graph)`.

### 🟡 Retention check ignores units, `backend/tests/test_compliance_docs.py:256`
Only the first number is compared. Changing a source from minutes to seconds with the same number, or editing the unit word, passes. Spec accepts this; mention in README limits.

## Nits
- ⚪ `backend/tests/test_compliance_docs.py:43`, `TS_NETWORK` also matches `fetch(` inside comments and strings, so it can give false positives (safe direction).
- ⚪ `docs/compliance/risk-classification.md` Sign off table is intentionally empty; the doc correctly says "proposed" until filled.

## Strengths
- Failure messages name the item and the file to edit, all problems are reported in one assertion, and the tests that prove drift detection (urllib.parse not flagged, changed limit named) are real behavior tests.
- The retention test reads shipped YAML, never `get_settings()`, so a developer's `.env` cannot change the result. Retention constants, config keys, agent rows, and LLM provider rows all check out against the code.
- providers.md honestly documents the litellm price-map download and unmasked screenshots, which is the kind of detail a compliance reviewer needs.

## Test coverage
8 tests pass offline with no LLM, DB, or browser. Provider, LLM provider, retention, agents, and parser paths are covered, including two negative tests. Not covered: failure paths for the agent-node check, the LLM-provider mismatch, the TS scan, and the Gaps one-to-one match (the spec's manual failure scenarios). No full-suite run, as instructed.
