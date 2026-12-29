# Backend scripts

## Overview

This area holds one off operations tools for backups, schema checks, vault care, and knowledge indexing. They do not run as part of the app. Some tools only read data. Others change real data or move files, so you check the header of a tool before you run it.

## Key files

| File | Owns |
|---|---|
| `backend/scripts/backup_local_data.py` | Moves old run files, reports, and saved project passwords into a dated backup folder (spec 0026). It deletes nothing and never opens a database |
| `backend/scripts/compare_schemas.py` | Compares the schema of two PostgreSQL databases. It only reads data (spec 0026) |
| `backend/scripts/rekey_vault.py` | Encrypts vault values again with `VAULT_ENCRYPTION_KEY`. It prints counts only, never a value |
| `backend/scripts/reindex_project_knowledge.py` | Indexes a project into its knowledge base through the same indexer the app uses (spec 0006) |
| `backend/scripts/eval_retrieval.py` | Measures live retrieval quality for one project against its real knowledge base (spec 0006) |
| `backend/scripts/benchmark_script_generation.py` | Generates and runs benchmark scripts three times each, with healing turned off (spec 0025) |
| `backend/scripts/backfill_ref_ids.py` | Fills missing scenario and test case ref ids in the database |
| `backend/scripts/verify_ref_ids.py` | Checks that all scenarios and test cases have ref ids |

## Commands

Run a tool as a module from the project root, for example `python -m backend.scripts.compare_schemas`. Each tool header shows its full command and its flags.

## Conventions

* Read the header of a tool first. It says if the tool only reads data, if it writes data, and if the app must be stopped.
* Tools that support a dry run flag print what they would do and change nothing. Prefer that run first when you are unsure.
* This folder is an exception to the ban on `SessionLocal()` in request paths (see `backend/database/AGENTS.md`). That ban still holds everywhere else.
* Secrets come from `.env` or the environment. Do not put a secret in a command you share or save.

## Gotchas

* `backup_local_data` moves files into `data/backups/<UTC time>/`. Run it once, with the app stopped, before the app starts on a new empty database.
* `rekey_vault` needs the app stopped. When any value can be read by neither key, it changes nothing at all.
* `reindex_project_knowledge` writes to the same store as the app. Run it while the server is stopped, or at a quiet time.
* `eval_retrieval` and `benchmark_script_generation` call live services. They cost time and may cost money, and a missing login makes a benchmark incomplete, not passed.
* `benchmark_script_generation` keeps its projects and scripts in its own JSON store under `data/benchmark/`, never in the app database.

_Drafted by /audit from the repo, worth a quick human pass. Edit freely: once a line stops matching this draft, later runs treat it as curated and will flag rather than overwrite it._
