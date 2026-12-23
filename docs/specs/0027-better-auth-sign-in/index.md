# 0027. Sign in with Better Auth, open sign up with admin approval

**Date**: 2026-12-22
**Status**: Accepted

## Summary

Sign in moves from FastAPI's own JWT login to Better Auth, running in the Next.js app against the same database as FastAPI (Supabase PostgreSQL, or the local SQLite file). People can sign in with email and password, Google, or GitHub. Anyone can ask for an account, but nobody signs in until an Admin or Superadmin approves the request on **Settings → Users**. Emails go through the backend's SMTP settings. Roles, permissions, and project access stay in FastAPI unchanged; only how FastAPI learns who the caller is changes.

## Requirements

**User stories**:
- As a new user, I want to ask for an account myself, with email or Google or GitHub, so that an admin does not have to type my details.
- As an Admin or Superadmin, I want an email for every request and a list in Settings where I approve with a role or reject, so that only people I know get in.
- As a user, I want to confirm my email and reset a forgotten password myself.

**Acceptance criteria**:

- **AC-1 (sign up never signs in)**: `POST /api/auth/sign-up/email` creates a user with `approval_status = 'pending'`, no role, and `email_verified = false`, and sends a confirmation email. No session is made. A sign up body that sets `role` is refused; `approvalStatus` and `isActive` in the body are ignored.
- **AC-2 (pending users cannot sign in)**: sign in by any method of a user who is not approved answers 403 `PENDING_APPROVAL` (email) or redirects to `/login?error=PENDING_APPROVAL` (Google, GitHub). A deactivated user gets `ACCOUNT_DEACTIVATED`. An unconfirmed email gets `EMAIL_NOT_VERIFIED`, and the page offers to send the link again.
- **AC-3 (deciders are told)**: each new request emails every approved, active Admin and Superadmin, with a link to `/settings/users`, and tells Admins and Superadmins who have the app open through an in-app toast and a pending count on the sidebar. A failed email never fails the sign up.
- **AC-4 (approve)**: `POST /api/v1/admin/users/{id}/approve` with a role (Stakeholder by default) sets the role, `approved`, and active, writes an audit entry, and emails the applicant. Only a Superadmin may approve as Superadmin (403 otherwise). An unknown role or an already decided request answers 400, an unknown id 404.
- **AC-5 (reject)**: `POST /api/v1/admin/users/{id}/reject` deletes the user, with their accounts and sessions, writes an audit entry, and emails the applicant.
- **AC-6 (who decides)**: the pending list needs `Users.view`, approve and reject need `Users.approve` (Admin and Superadmin). Tester and Stakeholder get 403.
- **AC-7 (FastAPI reads the session)**: every protected route accepts the `better-auth.session_token` cookie (or `__Secure-` form) or `Authorization: Bearer <signed token>`. The HMAC-SHA256 signature is checked with `BETTER_AUTH_SECRET`, then the session row must exist and not be expired, and the user must be active and approved. Anything else is 401. Cookie writes from another origin are still refused.
- **AC-8 (first Superadmin)**: on a database with no approved Superadmin, a sign up with `INITIAL_SUPERADMIN_EMAIL` becomes an approved Superadmin. After that the variable does nothing.
- **AC-9 (old login gone)**: `/api/v1/auth/login`, `/auth/refresh`, `/auth/logout`, and `POST /api/v1/admin/users` no longer exist, and the `refresh_tokens` table is dropped.
- **AC-10 (limits)**: sessions last 7 days, refreshed once a day of use. Confirmation and reset links last 1 hour. Python and TypeScript hold the same numbers, and a test fails when they differ.
- **AC-11 (local and test databases)**: on SQLite or a local PostgreSQL, development accounts are seeded approved with a Better Auth compatible password, so the browser tests sign in through `/api/auth/sign-in/email`. On Supabase nothing is seeded.

## Design

| Part | Where |
|---|---|
| Better Auth config, hooks, emails | `frontend/lib/auth/server.ts`, `email.ts`, `providers.ts` |
| Live sign up notifications (in-app toast and pending badge) | `frontend/lib/server/signup-notifications.ts`, `frontend/app/api/notifications/stream/route.ts`, `frontend/components/shell/signup-notifications.tsx` |
| Internal email route (backend SMTP) | `POST /api/v1/internal/email` in `backend/main.py` |
| Database for Better Auth (`pg` pool, max 3, or `node:sqlite`) | `frontend/lib/auth/database.ts` |
| Handler | `frontend/app/api/auth/[...all]/route.ts` |
| Pages | `/login`, `/signup`, `/verify-email`, `/forgot-password`, `/reset-password`, `/pending` |
| Session check in FastAPI | `backend/dependencies/auth_dependencies.py:session_user`, `backend/services/auth_service.py` |
| Approval | `backend/services/user_approval_service.py`, routes in `backend/main.py`, `frontend/components/settings/users-tab.tsx` |
| Schema | migration `f7b2c4e9a031`: `users` gains `email_verified`, `image`, `approval_status`; new `auth_sessions`, `auth_accounts`, `auth_verifications` with row level security; `refresh_tokens` dropped |

Better Auth's user model is mapped onto the existing `users` table, so every foreign key to `users.id` keeps working. `role`, `is_active`, and `approval_status` are Better Auth fields with `input: false`.

## Configuration

Root `.env`: `BETTER_AUTH_SECRET`, `APP_URL`, `WORKSPACE_WEBHOOK_SECRET`, and the `SMTP_*` mail settings used by sign in and approval emails.
`frontend/.env.local`: `BETTER_AUTH_SECRET` (same value), `BETTER_AUTH_URL`, `REPOSITORY_PROVIDER`, `DATABASE_URL`, `WORKSPACE_WEBHOOK_SECRET` (same value, for the backend's internal email route), `INITIAL_SUPERADMIN_EMAIL`, `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET`, `GITHUB_CLIENT_ID`/`GITHUB_CLIENT_SECRET`. OAuth callback addresses: `<BETTER_AUTH_URL>/api/auth/callback/google` and `/github`. None of these are `NEXT_PUBLIC_`.

## Out of scope

- Moving the script engine out of the Next.js process (see the risk in [rationale.md](rationale.md)).
- Dropping the unused `users.password_hash` column.
- Expiring sign up requests nobody decides (listed as a gap in `docs/compliance/retention.md`).
