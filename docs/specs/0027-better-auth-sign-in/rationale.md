# 0027. Rationale: Better Auth sign in

The build spec is [index.md](index.md). This file records why.

## Context

FastAPI had its own login: bcrypt passwords, JWT access and refresh tokens in `agentic_access` and `agentic_refresh` cookies, and a `refresh_tokens` table. An Admin created every account. The team wanted self service sign up, Google and GitHub, email confirmation, and password reset, which a hand built login would have to grow piece by piece.

## Decisions

**Better Auth runs in Next.js, FastAPI reads its sessions.** Better Auth is a TypeScript library, and the browser already talks to the Next.js app. FastAPI keeps every permission check and reads the session row in the shared database with one indexed query. The alternative, FastAPI calling `/api/auth/get-session` on each request, adds a network hop per API call and a dependency between the two servers at runtime.

**Database sessions, not JWTs.** A rejected or deactivated user loses access at their next request, because FastAPI checks the user row every time. Session rows also make sign out real.

**Map onto `users`.** Projects, memberships, audit logs, and token usage all reference `users.id`. Keeping the table means no foreign key changes. Better Auth's own tables get an `auth_` prefix and snake_case columns to match the rest of the schema.

**Approval as a column, refused in `session.create.before`.** One hook covers email and OAuth sign in. A rejected request deletes the user so the address can ask again later.

**Same secret in both servers.** FastAPI checks the cookie's HMAC itself, so a forged token is refused before any database read.

**SQLite stays supported.** Tests and browser tests run on the SQLite fallback. Better Auth uses `node:sqlite` on the same file, so the whole sign in flow is tested without Supabase. The id format difference (32 hex on SQLite, dashed on PostgreSQL) is handled by `generateId` and `credential_account_id`.

**Start fresh on Supabase.** The 7 existing users had bcrypt hashes Better Auth can't read. Everyone signs up again, and `INITIAL_SUPERADMIN_EMAIL` makes the first Superadmin.

## Risks

- Generated test scripts run inside the Next.js server, whose `process.env` now holds `BETTER_AUTH_SECRET`, `DATABASE_URL`, `WORKSPACE_WEBHOOK_SECRET`, and the OAuth secrets. Scripts get a stand-in `process` and pass `requireSafeScript`, but an escape now exposes more. Moving the engine to its own process is a follow up.
- Both servers must use the same database and secret. A mismatch shows as sign in working and every API call answering 401.
- The `pg` pool takes up to 3 of the Supabase Free plan's 60 connections.
