# 0019. Rationale: SQLite fallback schema sync

## Context

With `REPOSITORY_PROVIDER=json`, projects and test data live in JSON files, but authentication, roles, memberships, audit logs, chat, token usage and more live in SQLAlchemy tables. For this provider `backend/database/db.py` points the engine at `backend/database/local_fallback.db`, and `on_startup` in `backend/main.py` builds it with `Base.metadata.create_all(engine)`.

`create_all` creates a table that doesn't exist, and does nothing to one that does. Every column added to an existing model since an install first started is missing from that install's file. Alembic never runs there: its migrations target PostgreSQL, none use batch mode (which SQLite needs for most `ALTER` operations), and the file has no `alembic_version` table.

The drift is real and growing. On the local install, `projects` has 18 of the model's columns, and 27 columns are missing across `projects`, `executions`, `scenarios`, `test_cases` and `object_elements`. Any ORM read of a full row on these tables fails with `no such column`. It has caused two bugs so far:
- project membership assignment failed (fixed by writing the placeholder row column by column, `backend/services/project_membership.py`);
- audit entries for JSON projects were silently dropped, because `log_audit` loaded a full `ProjectDB` and a broad `except` swallowed the error (fixed in `ce3d2f2` by selecting only the id).

Both fixes were local. The next feature that reads a full row on a drifted table will break the same way, often silently. All 27 missing columns today are nullable or have a server default, so SQLite's `ADD COLUMN` (which only accepts a column that can be filled for existing rows) could add every one.

## Options considered

### Option 1: Add missing columns and indexes at startup

After `create_all`, compare each existing table to the model and run `ALTER TABLE ADD COLUMN` and `CREATE INDEX` for what is missing.

**Pros**:
- Small, keeps all data, and covers every missing column today.
- Runs automatically on every install with no command to remember.

**Cons**:
- A second schema path beside Alembic, limited to additions.
- Can't add a NOT NULL column without a default, so it needs a rule and a guard.

### Option 2: Run Alembic on SQLite too

One migration history for both databases, with `render_as_batch=True` and a stamp for existing files.

**Pros**:
- One source of truth for every schema change, including renames and type changes.

**Cons**:
- All 38 migrations were written for PostgreSQL and would each need proving on SQLite (partial indexes, server defaults, constraint changes).
- Existing files have no `alembic_version`, so each needs a correct stamp guessed from its live shape, which is error prone on drifted installs.

### Option 3: Recreate the fallback database when it drifts

Detect drift, back up the file, rebuild with `create_all`.

**Pros**:
- Simplest code, always an exact match.

**Cons**:
- Loses users, memberships, refresh tokens, chat history and audit entries in the fallback, and audit history is a compliance record (spec 0018).

### Option 4: Guard test only

A test fails when code loads a full ORM row that an older schema can't serve.

**Pros**:
- No runtime change.

**Cons**:
- Leaves every existing install drifted, and a test can't find every full row read, so silent failures keep happening.

## Rationale

The forces are: existing installs hold data that must survive (audit history especially), the drift today is additions only, and the team already hit two silent failures from it. Option 1 fixes the actual failure, missing columns, on every install at its next start, with no data loss and no new tooling. Option 2 is the more complete answer in theory, but it costs proving 38 PostgreSQL migrations on SQLite and stamping drifted files correctly, for a fallback database that only ever gained columns. Option 3 throws away the audit record. Option 4 alone doesn't fix installs that are already broken.

Option 1's weakness is a column SQLite can't add. Stopping startup on one (rather than adding it looser, or skipping it) keeps the app from serving with a schema it knows is behind, which is exactly how the audit bug stayed hidden. The baseline lint test moves that failure to the change that introduces the column, so in practice startup never meets it. Rename, type change and drop handling are left out because none have happened, and adding them would be designing for a problem not yet seen.

Settled during design (pick, then the runner up):
- Columns added in one transaction, indexes each in their own: one bad unique index can't undo the column work. Runner up: one transaction for both, simpler but brittle.
- A duplicate column error counts as done: two processes starting together both succeed. Runner up: a file lock, more machinery for a rare case.
- Columns added without a `REFERENCES` clause: what `CreateColumn` emits, and enough for a local fallback. Runner up: hand built DDL with the clause, more code to keep correct.
- Module in `backend/database/`, next to `db.py`, since it is engine level setup, not business behavior.
