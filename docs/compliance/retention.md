# How long data is kept

Every named retention limit in the code or the shipped settings, and every store that has no deletion at all. `backend/tests/test_compliance_docs.py` reads the **Retention** table and fails when a limit here differs from the setting or constant it names, when that source does not exist, or when the **Retention** rows marked `none` and the **Gaps** rows do not match one to one.

The limits are the shipped defaults in `backend/config/default_config.yaml` and module constants. A deployment can override a setting in `.env`; that is a deployment fact and this document does not track it.

Storage is the JSON store under `backend/database/` by default, or PostgreSQL when configured (see `backend/database/AGENTS.md`). "Where it lives" names both where they differ.

Some inputs are never stored, so they have no limit. A golden case file uploaded for import (CSV, XLSX, JSON, PDF, or DOCX) and the Jira issues read for a golden import (spec 0023) are parsed in memory for the preview and then dropped; only the rows a person confirms are stored, as golden test cases.

## Retention

| Data | Limit | Source |
|---|---|---|
| Chat threads and messages | 90 days | `config:chat.retention_days` |
| Sign in sessions (Better Auth, spec 0027; extended once a day while in use, deleted on sign out) | 7 days | `backend.services.auth_service:SESSION_DAYS` |
| Email confirmation and password reset links | 1 hours | `backend.services.auth_service:EMAIL_LINK_HOURS` |
| Emails held by the SMTP server | set by the provider | `external` |
| Self healing runs | 200 runs per project | `backend.models.healing_run:HEALING_RUNS_KEEP` |
| Decided script heals | 10 decided per test case | `backend.models.script_heal:SCRIPT_HEAL_DECIDED_KEEP` |
| Agent activity of idle runs (in memory) | 3600 seconds | `backend.services.agent_activity:IDLE_RUN_TTL_SECONDS` |
| Object repository scan status (in memory) | 3600 seconds | `config:object_repository.scan_status_ttl_seconds` |
| Knowledge documents deleted locally, resweep of the RAGFlow copy | 30 minutes | `config:rag.delete_resweep_minutes` |
| Accessibility scan marked stale | 900 seconds | `config:accessibility.scan_stale_after_seconds` |
| Visual scan marked stale | 900 seconds | `config:visual.scan_stale_after_seconds` |
| Golden scoring run progress (in memory) | 3600 seconds | `backend.services.golden_scoring_jobs:FINISHED_JOB_TTL_SECONDS` |
| Jira defect details cache (in memory) | 300 seconds | `backend.services.defect_cache:DEFECT_CACHE_TTL_SECONDS` |
| Site content of project pages: names, dropdown options, and field rules, never field values (in memory, per project, at most 200 pages; whether read locally or by TinyFish; cleared when the target URL changes or TinyFetch is switched off) | 3600 seconds | `config:site_reader.cache_ttl_seconds` |
| Reviewer feedback on generated output (decisions, reasons, and changed fields of scenarios, test cases, scripts, and bug drafts, spec 0028), per project and artifact type; the oldest is dropped on insert, and all of it is deleted with the project | 500 entries | `config:refinement.feedback_retention_per_project` |
| Prompts and answers held by LLM providers | set by the provider | `external` |
| Traces held by LangSmith | set by the provider | `external` |
| Page addresses and page content held by TinyFish (its documentation does not say how long) | set by the provider | `external` |
| Issues, comments, and attachments in Jira | set by the provider | `external` |
| Documents held by RAGFlow | set by the provider | `external` |
| Executions and their results | kept until deleted | `none` |
| Screenshots, videos, traces, and reports of runs, visual captures and diffs, replaced visual baselines (counted from the day they were replaced), and accessibility element screenshots (the captured copy, on this machine or in Supabase Storage) | 7 days | `config:storage.retention_days` |
| Local copies of run files already in Supabase Storage, and the original run folders under `frontend/artifacts/` and `frontend/public/artifacts/` (a run in progress and saved browser sessions stay) | 24 hours | `config:storage.local_copy_hours` |
| Report files from before spec 0026, task 6 | kept until deleted | `none` |
| Active visual baselines, and visual images from before spec 0026, task 7 | kept until deleted | `none` |
| Token usage records | kept until deleted | `none` |
| Approval records and audit log entries | kept until deleted | `none` |
| AI provenance fields | kept until deleted | `none` |
| Uploaded knowledge files | kept until deleted | `none` |
| Requirements, scenarios, and test cases | kept until deleted | `none` |
| Golden test cases and golden scores | kept until deleted | `none` |
| Bug reports, accessibility reports, and visual reports | kept until deleted | `none` |
| User accounts | kept until deleted | `none` |
| Sign up requests not yet decided | kept until deleted | `none` |
| Project credentials in the vault | kept until deleted | `none` |
| Healing digest entries that could not be delivered | kept until deleted | `none` |

## Gaps

Stores with no deletion except by hand or by deleting the project. Each suggested limit is a proposal for a later step, not a decision.

The weekly healing digest queue removes an entry once every recipient has received it. An entry whose sending keeps failing for a recipient, or that was queued before mail was switched off, stays with no limit, so that part is listed here.

| Data | Where it lives | Suggested limit |
|---|---|---|
| Executions and their results | `executions` table, or the JSON project store | 180 days, keeping the latest run per test case |
| Report files from before spec 0026, task 6 | `data/reports/` and `data/professional_reports/` | Delete by hand once no one needs them; new reports are run files with the 7 day limit |
| Active visual baselines, and visual images from before spec 0026, task 7 | Active baselines in `data/run_files/` or Supabase Storage. Older images in `frontend/artifacts/visual/` | Baselines while active, decided in spec 0026; they go with the project. Older images 7 days |
| Token usage records | `token_usage` table, or `backend/database/token_usage.jsonl` | 13 months, so a year can be compared |
| Approval records and audit log entries | Approval fields on test cases, `audit_logs` table | Keep as long as the test case, audit log 2 years |
| AI provenance fields | `ai_provenance` on scenarios, test cases, results, bug reports, and script heals | Same as the item it describes |
| Uploaded knowledge files | `data/projects/<project>/`, `documents` and `knowledge_entries` tables, and RAGFlow | While the project exists |
| Requirements, scenarios, and test cases | `requirements`, `scenarios`, `test_cases` tables, or the JSON project store | While the project exists |
| Golden test cases and golden scores | `golden_test_cases`, `golden_scores` tables, or `backend/database/golden_store.json` | While the project exists; removed with the project, a score with its test case |
| Bug reports, accessibility reports, and visual reports | `bug_reports`, `accessibility_reports`, `visual_reports` tables | 1 year |
| User accounts | `users` table, and their `auth_accounts` sign in methods (password hash or OAuth tokens). A rejected sign up request is deleted at once, with its sessions and sign in methods | 1 year after last sign in, then disable and remove |
| Sign up requests not yet decided | `users` rows with `approval_status` `pending` | 30 days, then delete as if rejected |
| Project credentials in the vault | `backend/database/vault.json`, encrypted with the Fernet key in `VAULT_ENCRYPTION_KEY` (`.env` only; the server does not start without it). A vault written before that key existed used a key from the git history until `python -m backend.scripts.rekey_vault` encrypts it again. Older copies, such as those `backup_local_data` moved to `data/backups/`, stay readable with the old key until deleted | While the project exists; removed with it |
| Healing digest entries that could not be delivered | `backend/database/healing_digest_store.json` (recipient emails and the healing summary) | Drop after 4 weekly attempts |
