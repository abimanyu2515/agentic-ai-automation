# Verify: Better Auth sign in · spec 0027 · updated 2026-12-22

_Steps derived from spec 0027 acceptance criteria. `/check verify` runs these; `/test` locks the durable ones._

## Commands

- [x] `pytest -q backend/tests/test_better_auth_session.py backend/tests/test_user_approval.py backend/tests/test_rbac.py backend/tests/test_route_audit.py` → all pass → AC-4 to AC-7, AC-9
- [x] `pnpm --dir frontend test` (includes `tests/auth-server.test.ts`, a real Better Auth run on SQLite) → all pass → AC-1, AC-2, AC-7, AC-10, AC-11

## UI / manual, local database

- [ ] Open `/signup`, ask for an account → "Check your email" shows; the confirmation link prints in the Next.js console without SMTP configured → AC-1
- [ ] Sign in before confirming → "Confirm your email first" with a resend button. After confirming → "waiting for approval" → AC-2
- [ ] As `admin@agenticai.com`, open Settings → Users → the request is listed with a count. Approve as Tester → the user signs in and `/api/v1/auth/me` shows Tester → AC-4
- [ ] Ask for a second account and reject it → it is gone from the list and the database → AC-5
- [ ] As a Tester, Settings → Users shows no approve or reject buttons → AC-6
- [ ] Forgot password → link → new password → sign in works → AC-10

## With Supabase and real providers (not tried yet)

- [x] Apply migration `f7b2c4e9a031` (applied 2026-12-22 as SQL, because Supabase was at revision `b4d1e7f9a027`, which this repo lacks); `list_tables` shows the three `auth_` tables with row level security; security advisors report nothing new
- [x] Sign up with `INITIAL_SUPERADMIN_EMAIL` → signed in as Superadmin after confirming → AC-8
- [ ] Sign up with another address → the Superadmin gets the SMTP email → AC-3
- [ ] While an Admin or Superadmin has the app open, sign up with another address -> an in-app toast names the request and the Master Settings sidebar shows the pending count -> AC-3
- [ ] Continue with Google and with GitHub → `/login?error=PENDING_APPROVAL` until approved, then signed in → AC-2
