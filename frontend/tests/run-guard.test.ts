import * as fs from 'fs';
import * as path from 'path';
import { NextRequest } from 'next/server';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

const { getExecution, createExecution, engineRun } = vi.hoisted(() => ({ getExecution: vi.fn(), createExecution: vi.fn(), engineRun: vi.fn() }));
vi.mock('@/lib/playwright/execution-queue', () => ({
  executionQueue: {
    getExecution, createExecution, runInTurn: async (_id: string, run: () => unknown) => run(), getAllExecutions: () => [], getQueue: () => [], getCurrentExecution: () => null,
  },
}));
vi.mock('@/lib/playwright/execution-engine', () => ({
  ExecutionEngine: class {
    run = engineRun;
    validateScript = async () => ({ valid: true });
  },
}));

import { POST as execute } from '../app/api/execute/route';
import { GET as status, PUT as control } from '../app/api/status/route';
import { guardExecution, guardProject, hasWorkspaceSecret } from '../lib/server/run-guard';

const PROJECT = '11111111-1111-4111-8111-111111111111';
const RUN = '22222222-2222-4222-8222-222222222222';
const fastApi = vi.fn();
let user = 0;

// A new cookie per test, because allowed answers are reused for 10 seconds.
const request = (address = '/api/status', init: ConstructorParameters<typeof NextRequest>[1] = {}) =>
  new NextRequest(`http://localhost:3000${address}`, {
    ...init,
    headers: { cookie: `better-auth.session_token=user${user}`, ...(init.headers as Record<string, string>) },
  });
const answer = (code: number, body: unknown) => fastApi.mockImplementation(async () => Response.json(body, { status: code }));
const statusOf = (result: Awaited<ReturnType<typeof guardProject>>) => (result.ok ? 200 : result.response.status);

beforeEach(() => {
  user += 1;
  vi.stubGlobal('fetch', fastApi);
  vi.spyOn(console, 'error').mockImplementation(() => {});
  getExecution.mockReturnValue(undefined);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.resetAllMocks();
});

test('FastAPI is asked with the caller\'s cookie, and its answer is used', async () => {
  answer(200, { project_id: PROJECT });
  expect(await guardProject(request(), 'create', PROJECT)).toEqual({ ok: true, projectId: PROJECT });
  const [address, init] = fastApi.mock.calls[0];
  expect(address).toBe(`http://127.0.0.1:8000/api/v1/auth/authorize?module=Executions&action=create&project_id=${PROJECT}`);
  expect(init.headers).toEqual({ cookie: `better-auth.session_token=user${user}` });

  for (const code of [401, 403, 404]) {
    answer(code, { detail: `reason ${code}` });
    const result = await guardProject(request(), 'create', PROJECT);
    expect(statusOf(result)).toBe(code);
    if (!result.ok) expect(await result.response.json()).toEqual({ error: `reason ${code}` });
  }
});

test('a check that cannot be made never allows the request', async () => {
  fastApi.mockRejectedValue(new TypeError('fetch failed'));
  expect(statusOf(await guardProject(request(), 'view', PROJECT))).toBe(503);
  for (const [code, body] of [[500, {}], [422, {}], [200, {}], [200, null], [204, null], [307, {}]] as const) {
    fastApi.mockImplementation(async () => new Response(code === 204 ? null : JSON.stringify(body), { status: code }));
    expect(statusOf(await guardProject(request(), 'view', PROJECT)), String(code)).toBe(503);
  }
});

test('an allowed view is reused for 10 seconds, for the same user only', async () => {
  vi.useFakeTimers();
  answer(200, { project_id: PROJECT });
  await guardProject(request(), 'view', PROJECT);
  await guardProject(request(), 'view', PROJECT);
  expect(fastApi).toHaveBeenCalledTimes(1);

  await guardProject(request('/', { headers: { cookie: 'better-auth.session_token=someone-else' } }), 'view', PROJECT);
  expect(fastApi).toHaveBeenCalledTimes(2);

  vi.advanceTimersByTime(10_001);
  answer(403, { detail: 'no' });
  expect(statusOf(await guardProject(request(), 'view', PROJECT))).toBe(403);
});

test('an allowed start is never reused, and a view does not allow a start', async () => {
  answer(200, { project_id: PROJECT });
  await guardProject(request(), 'view', PROJECT);
  await guardProject(request(), 'create', PROJECT);
  answer(403, { detail: 'no' });
  expect(statusOf(await guardProject(request(), 'create', PROJECT))).toBe(403);
});

test('the project of a run comes from the queue, else from FastAPI', async () => {
  answer(200, { project_id: PROJECT });
  getExecution.mockReturnValue({ metadata: { projectId: PROJECT } });
  await guardExecution(request(), 'create', RUN);
  expect(fastApi.mock.calls[0][0]).toContain(`project_id=${PROJECT}`);

  for (const unknown of [undefined, {}, { metadata: { projectId: 'demo-project' } }]) {
    getExecution.mockReturnValue(unknown);
    await guardExecution(request(), 'create', RUN);
    expect(fastApi.mock.lastCall![0]).toContain(`execution_id=${RUN}`);
  }
  fastApi.mockClear();
  expect(statusOf(await guardExecution(request(), 'view', '../../x'))).toBe(404);
  expect(fastApi).not.toHaveBeenCalled();
});

test('the secret must match, and an empty one matches nothing', () => {
  const withSecret = (secret: string) => hasWorkspaceSecret(request('/', { headers: { 'X-Webhook-Secret': secret } }));
  vi.stubEnv('WORKSPACE_WEBHOOK_SECRET', 'right');
  expect(withSecret('right')).toBe(true);
  expect(withSecret('wrong')).toBe(false);
  expect(hasWorkspaceSecret(request())).toBe(false);
  vi.stubEnv('WORKSPACE_WEBHOOK_SECRET', '');
  expect(withSecret('')).toBe(false);
  expect(withSecret('right')).toBe(false);
});

test('a refused start queues nothing', async () => {
  const start = (body: unknown) => execute(request('/api/execute', { method: 'POST', body: JSON.stringify(body) }));
  for (const code of [401, 403]) {
    answer(code, { detail: 'no' });
    expect((await start({ script: 'x', projectId: PROJECT })).status).toBe(code);
  }
  fastApi.mockRejectedValue(new TypeError('fetch failed'));
  expect((await start({ script: 'x', projectId: PROJECT })).status).toBe(503);
  expect((await start({ script: 'x' })).status).toBe(400);
  expect((await start({ script: 'x', projectId: 'demo-project' })).status).toBe(400);
  expect(createExecution).not.toHaveBeenCalled();
});

test('a run records video only when its test case turned it on', async () => {
  createExecution.mockReturnValue(RUN);
  const start = async (check: object, testCaseIds = ['t1']) => {
    answer(200, { project_id: PROJECT, script: 'x', ...check });
    await execute(request('/api/execute', { method: 'POST', body: JSON.stringify({ script: 'x', projectId: PROJECT, testCaseIds }) }));
    return engineRun.mock.lastCall![0].recordVideo;
  };
  expect(await start({ record_video: true })).toBe(true);
  expect(await start({ record_video: false })).toBe(false);
  expect(await start({})).toBe(false);
  expect(await start({ record_video: true }, [])).toBe(false); // A draft.
});

test('status: one target is needed, and the secret reads but never controls', async () => {
  vi.stubEnv('WORKSPACE_WEBHOOK_SECRET', 'right');
  expect((await status(request('/api/status'))).status).toBe(400);
  expect((await status(request(`/api/status?id=${RUN}&projectId=${PROJECT}`))).status).toBe(400);

  const headers = { 'X-Webhook-Secret': 'right' };
  getExecution.mockReturnValue({ metadata: { projectId: PROJECT } });
  answer(401, { detail: 'no' });
  expect((await status(request(`/api/status?id=${RUN}`, { headers }))).status).toBe(200);
  expect((await control(request(`/api/status?id=${RUN}&action=stop`, { method: 'PUT', headers }))).status).toBe(401);
});

// A new route under app/api must check its caller, or be named here with a reason.
test('every Next.js API route uses the run guard', () => {
  const root = path.join(__dirname, '../app/api');
  const files = fs.readdirSync(root, { recursive: true, encoding: 'utf8' }).filter((file) => file.endsWith('route.ts'));
  expect(files.length).toBeGreaterThan(5);
  for (const file of files) {
    // Says only whether FastAPI answers, also to someone whose login ended.
    if (path.dirname(file) === 'backend-status') continue;
    // Better Auth's own routes (spec 0027): sign in itself, so no login to check yet.
    if (path.dirname(file).replaceAll('\\', '/') === 'auth/[...all]') continue;
    const source = fs.readFileSync(path.join(root, file), 'utf8');
    const handlers = source.match(/export (async )?function (GET|POST|PUT|PATCH|DELETE)/g) ?? [];
    const checks = source.match(/await guard(Project|Execution|Decider)\(/g) ?? [];
    expect(checks.length, file).toBeGreaterThanOrEqual(handlers.length);
  }
});
