// Better Auth on the app's own tables (spec 0027), run for real against a SQLite
// file that FastAPI's SQLAlchemy models created. It proves the field maps in
// lib/auth/server.ts match backend/database/db_models.py, and that FastAPI
// accepts the session Better Auth makes. Skips when Python is not available.
import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { afterAll, beforeAll, describe, expect, test, vi } from 'vitest';

const REPO = path.resolve(import.meta.dirname, '..', '..');
const SECRET = 'test-only-better-auth-secret-0123456789abcdef';
const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'auth-server-'));
const file = path.join(folder, 'auth.db');
const python = ['python', 'python3'].find((name) => spawnSync(name, ['--version']).status === 0);

/** Run Python in the repository with FastAPI's settings pointed at the test file. */
function py(code: string): string {
  return execFileSync(python!, ['-c', code], {
    cwd: REPO,
    encoding: 'utf8',
    env: {
      ...process.env, REPOSITORY_PROVIDER: 'json', SQLITE_FALLBACK_URL: `sqlite:///${file.replaceAll('\\', '/')}`,
      BETTER_AUTH_SECRET: SECRET, PYTHONIOENCODING: 'utf-8',
    },
  }).trim();
}

const sent: { to: string | string[]; subject: string; link?: string }[] = [];
vi.mock('@/lib/auth/email', async (original) => ({
  ...(await original<typeof import('@/lib/auth/email')>()),
  sendEmail: async (to: string | string[], subject: string, _text: string, link?: string) => {
    sent.push({ to, subject, link });
  },
}));

test('the limits match the ones FastAPI documents', async () => {
  const source = fs.readFileSync(path.join(REPO, 'backend', 'services', 'auth_service.py'), 'utf8');
  const constant = (name: string) => Number(new RegExp(`^${name} = (\\d+)$`, 'm').exec(source)?.[1]);
  const server = fs.readFileSync(path.join(REPO, 'frontend', 'lib', 'auth', 'server.ts'), 'utf8');
  for (const name of ['SESSION_DAYS', 'EMAIL_LINK_HOURS']) {
    const value = Number(new RegExp(`export const ${name} = (\\d+);`).exec(server)?.[1]);
    expect(value, name).toBe(constant(name));
    expect(value, name).toBeGreaterThan(0);
  }
});

describe.skipIf(!python)('Better Auth on the app tables', () => {
  let auth: typeof import('@/lib/auth/server').auth;

  beforeAll(async () => {
    py(`
import backend.database.db_models
from backend.database.db import Base, engine
from sqlalchemy.orm import Session
from backend.database.db_models import RoleDB, UserDB
Base.metadata.create_all(engine)
with Session(engine) as db:
    db.add_all([RoleDB(name=name) for name in ("Superadmin", "Admin", "Tester", "Stakeholder")])
    db.add(UserDB(email="boss@example.com", full_name="Boss", role="Admin"))
    db.commit()
`);
    process.env.REPOSITORY_PROVIDER = 'json';
    process.env.SQLITE_FALLBACK_URL = `sqlite:///${file.replaceAll('\\', '/')}`;
    process.env.BETTER_AUTH_SECRET = SECRET;
    process.env.BETTER_AUTH_URL = 'http://localhost:3000';
    ({ auth } = await import('@/lib/auth/server'));
  }, 60_000);

  // node:sqlite keeps the file open on Windows until the process ends, so a locked file stays behind in the temp folder.
  afterAll(() => {
    try {
      fs.rmSync(folder, { recursive: true, force: true });
    } catch {}
  });

  const signIn = () =>
    auth.api.signInEmail({ body: { email: 'pat@example.com', password: 'a-long-password' }, asResponse: true });

  test('sign up waits for approval, then the session works in FastAPI', async () => {
    // A sign up request can't give itself a role, approve itself, or set a password hash.
    await auth.api.signUpEmail({
      body: { name: 'Mal', email: 'mal@example.com', password: 'a-long-password', approvalStatus: 'approved', isActive: true, passwordHash: 'x' } as never,
    }).catch(() => undefined);
    await expect(auth.api.signUpEmail({
      body: { name: 'Mal', email: 'mal2@example.com', password: 'a-long-password', role: 'Superadmin' } as never,
    })).rejects.toThrow(/not allowed/);
    const mal = new DatabaseSync(file).prepare('SELECT role, approval_status FROM users WHERE email = ?').get('mal@example.com');
    expect(mal ?? { role: null, approval_status: 'pending' }).toMatchObject({ role: null, approval_status: 'pending' });
    sent.length = 0;

    await auth.api.signUpEmail({ body: { name: 'Pat', email: 'pat@example.com', password: 'a-long-password' } });
    const row = new DatabaseSync(file).prepare('SELECT id, role, approval_status, password_hash FROM users WHERE email = ?').get('pat@example.com') as Record<string, unknown>;
    expect(row).toMatchObject({ role: null, approval_status: 'pending', password_hash: '' });
    expect(String(row.id)).toMatch(/^[0-9a-f]{32}$/);
    expect(sent.map(({ subject }) => subject).sort()).toEqual(['Confirm your email address', 'New sign up request']);
    expect(sent.find(({ subject }) => subject === 'New sign up request')!.to).toEqual(['boss@example.com']);

    // Not confirmed yet.
    expect((await signIn()).status).toBe(403);

    // Confirmed, but not approved.
    const token = new URL(sent.find(({ subject }) => subject === 'Confirm your email address')!.link!).searchParams.get('token')!;
    await auth.api.verifyEmail({ query: { token } });
    const pending = await signIn();
    expect(pending.status).toBe(403);
    expect((await pending.json()).code).toBe('PENDING_APPROVAL');

    // Approved by an Admin through FastAPI's service.
    py(`
from sqlalchemy.orm import Session
from backend.database.db import engine
from backend.database.db_models import UserDB
from backend.services.user_approval_service import UserApprovalService
with Session(engine) as db:
    boss = db.query(UserDB).filter(UserDB.email == "boss@example.com").one()
    pat = db.query(UserDB).filter(UserDB.email == "pat@example.com").one()
    UserApprovalService(None, "http://localhost:3000").approve(db, boss, pat.id, "Tester")
`);
    const approved = await signIn();
    expect(approved.status).toBe(200);
    const cookie = approved.headers.getSetCookie().find((value) => value.startsWith('better-auth.session_token='))!;
    const value = cookie.split(';')[0].split('=').slice(1).join('=');

    // FastAPI reads the same session from the cookie value.
    const email = py(`
from urllib.parse import unquote
from sqlalchemy.orm import Session
from backend.database.db import engine
from backend.dependencies.auth_dependencies import session_user
with Session(engine) as db:
    user = session_user(db, ${JSON.stringify(value)})
    print(user.email if user else "none")
`);
    expect(email).toBe('pat@example.com');
  }, 60_000);

  test('a password set by FastAPI signs in through Better Auth', async () => {
    py(`
from sqlalchemy.orm import Session
from backend.database.db import engine
from backend.database.db_models import UserDB
from backend.services.auth_service import set_credential_password
with Session(engine) as db:
    user = UserDB(email="seed@example.com", full_name="Seed", role="Tester", email_verified=True)
    db.add(user)
    db.flush()
    set_credential_password(db, user.id, "admin123")
    db.commit()
`);
    const response = await auth.api.signInEmail({ body: { email: 'seed@example.com', password: 'admin123' }, asResponse: true });
    expect(response.status, await response.clone().text()).toBe(200);
  }, 60_000);
});
