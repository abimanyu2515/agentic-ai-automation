import { afterEach, describe, expect, test, vi } from 'vitest';
import { NextRequest } from 'next/server';

const { getSession, queryRows } = vi.hoisted(() => ({
  getSession: vi.fn(),
  queryRows: vi.fn(),
}));

vi.mock('@/lib/auth/server', () => ({
  auth: { api: { getSession } },
  authDatabase: { kind: 'sqlite' },
}));
vi.mock('@/lib/auth/database', () => ({ queryRows }));

import { guardDecider } from '../lib/server/run-guard';

const request = () => new NextRequest('http://localhost:3000/api/notifications/stream', {
  headers: { cookie: 'better-auth.session_token=abc' },
});

afterEach(() => {
  vi.clearAllMocks();
  vi.restoreAllMocks();
});

describe('decider guard', () => {
  test('requires a valid Better Auth session', async () => {
    getSession.mockResolvedValue(null);
    const result = await guardDecider(request());
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.response.status).toBe(401);
    expect(queryRows).not.toHaveBeenCalled();
  });

  test('accepts only an approved, active Admin or Superadmin', async () => {
    getSession.mockResolvedValue({ user: { id: 'user-1' } });
    for (const [role, status] of [['Admin', 200], ['Superadmin', 200], ['Tester', 403], ['Stakeholder', 403]] as const) {
      queryRows.mockResolvedValue([{ approval_status: 'approved', is_active: 1, role }]);
      const result = await guardDecider(request());
      expect(result.ok, role).toBe(status === 200);
      if (status === 200 && result.ok) expect(result.userId).toBe('user-1');
      if (!result.ok) expect(result.response.status).toBe(status);
    }

    for (const row of [
      { approval_status: 'pending', is_active: 1, role: 'Admin' },
      { approval_status: 'approved', is_active: 0, role: 'Admin' },
      { approval_status: 'approved', is_active: 1, role: null },
      undefined,
    ]) {
      queryRows.mockResolvedValue(row ? [row] : []);
      const result = await guardDecider(request());
      expect(result.ok).toBe(false);
      if (!result.ok) expect(result.response.status).toBe(403);
    }
  });

  test('a check that fails never allows the stream', async () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    getSession.mockRejectedValue(new Error('database down'));
    const result = await guardDecider(request());
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.response.status).toBe(503);
    expect(error).toHaveBeenCalled();
  });
});
