import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { ApiError, api, onSession } from '../lib/api/client';
import { routes, safeNext } from '../lib/routes';

const server = vi.fn();
beforeEach(() => vi.stubGlobal('fetch', server));
afterEach(() => {
  vi.unstubAllGlobals();
  server.mockReset();
});

const refreshCalls = () => server.mock.calls.filter(([path]) => path === '/api/auth/get-session').length;

/** A server whose login ran out, until it is refreshed. */
function expiredLogin(refreshStatus = 200) {
  let fresh = false;
  server.mockImplementation(async (path: string) => {
    await new Promise((resolve) => setTimeout(resolve, 1));
    if (path === '/api/auth/get-session') {
      fresh = refreshStatus === 200;
      return Response.json(fresh ? { session: {}, user: {} } : null, { status: refreshStatus === 401 ? 200 : refreshStatus });
    }
    return fresh ? Response.json({ path }) : Response.json({ detail: 'expired' }, { status: 401 });
  });
}

test('requests that fail together share one refresh, and each is repeated', async () => {
  expiredLogin();
  const answers = await Promise.all([1, 2, 3, 4, 5].map((n) => api(`/api/v1/thing/${n}`)));
  expect(answers).toEqual([1, 2, 3, 4, 5].map((n) => ({ path: `/api/v1/thing/${n}` })));
  expect(refreshCalls()).toBe(1);
});

test('a request that fails after the refresh is repeated without another one', async () => {
  let answerSlow = (_: Response) => {};
  let slowCalls = 0;
  let fresh = false;
  server.mockImplementation(async (path: string) => {
    if (path === '/api/auth/get-session') {
      fresh = true;
      return Response.json({ session: {}, user: {} });
    }
    if (path === '/slow' && slowCalls++ === 0) return new Promise<Response>((resolve) => (answerSlow = resolve));
    return Response.json({}, { status: fresh ? 200 : 401 });
  });
  const slow = api('/slow');
  await api('/fast');
  answerSlow(Response.json({}, { status: 401 }));
  await slow;
  expect(refreshCalls()).toBe(1);
});

test('a login that cannot be refreshed is announced, and the request fails once', async () => {
  expiredLogin(401);
  const states: string[] = [];
  const stop = onSession((state) => states.push(state));
  await expect(api('/api/v1/thing')).rejects.toMatchObject({ status: 401, message: 'expired' });
  expect(states).toEqual(['signed-out']);
  stop();
});

test('a backend that is down does not end the login', async () => {
  const states: string[] = [];
  const stop = onSession((state) => states.push(state));
  expiredLogin(500);
  await expect(api('/api/v1/thing')).rejects.toBeInstanceOf(ApiError);
  server.mockRejectedValue(new TypeError('fetch failed'));
  await expect(api('/api/v1/thing')).rejects.toMatchObject({ status: 0 });
  expect(states).toEqual([]);
  stop();
});

test('only a 401 checks the session, and the answers of Better Auth do not', async () => {
  server.mockImplementation(async () => Response.json({ detail: 'no' }, { status: 403 }));
  await expect(api('/api/v1/thing')).rejects.toMatchObject({ status: 403, message: 'no' });
  server.mockImplementation(async () => Response.json({ detail: 'Invalid email or password' }, { status: 401 }));
  await expect(api('/api/auth/sign-in/email', { method: 'POST', json: {} })).rejects.toMatchObject({ status: 401 });
  expect(refreshCalls()).toBe(0);
});

test('after sign in the app goes only to its own pages', () => {
  expect(safeNext('/projects/1/workspace?a=b#c')).toBe('/projects/1/workspace?a=b#c');
  for (const next of [
    null, '', 'projects', 'https://example.com', '//example.com', '/\\example.com', '/\t/example.com',
    '/.//example.com', '/x/..//example.com', 'javascript:alert(1)',
  ]) {
    expect(safeNext(next), String(next)).toBe('/');
  }
});

test('addresses leave out what is not set', () => {
  expect(routes.workspace('p', { test_case_id: 't', test_cycle_id: null })).toBe('/projects/p/workspace?test_case_id=t');
  expect(routes.workspace('p', { test_cycle_id: '' })).toBe('/projects/p/workspace');
});
