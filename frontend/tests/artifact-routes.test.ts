import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { GET as getListById } from '../app/api/artifacts/route';
import { GET as getList } from '../app/api/artifacts/[executionId]/route';
import { GET as getReport } from '../app/api/artifacts/[executionId]/report/route';
import { GET as getScreenshot } from '../app/api/artifacts/[executionId]/screenshot/[filename]/route';
import { GET as getScreenshots } from '../app/api/artifacts/[executionId]/screenshots/[filename]/route';
import { GET as getTrace } from '../app/api/artifacts/[executionId]/trace/route';
import { GET as getVideo } from '../app/api/artifacts/[executionId]/video/route';

// The artifact routes must only serve files from the execution's own folder.
// The caller check has its own tests, in run-guard.test.ts.
vi.mock('@/lib/server/run-guard', () => ({ guardExecution: async () => ({ ok: true, projectId: 'p' }) }));
// Files come from the folder only until the run has reported to FastAPI (spec 0026).
const run = vi.hoisted(() => ({ reported: false as boolean | undefined, isKnown: true }));
vi.mock('@/lib/playwright/execution-queue', () => ({ executionQueue: { getExecution: () => (run.isKnown ? { metadata: run } : undefined) } }));

const ID = '11111111-1111-4111-8111-111111111111';
const SECRET = 'API_KEY=secret';
const originalCwd = process.cwd();
let root: string;

function write(relative: string, content: string) {
  const file = path.join(root, relative);
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, content);
}

// Next.js hands the handlers already decoded params.
const call = (handler: any, params: Record<string, string>): Promise<Response> =>
  handler(new Request('http://localhost/'), { params: Promise.resolve(params) });

beforeEach(() => {
  run.reported = false;
  run.isKnown = true;
  root = fs.mkdtempSync(path.join(os.tmpdir(), 'workspace-routes-'));
  write('secret.env', SECRET);
  write('outside/report.html', SECRET);
  write('outside/video/run.webm', SECRET);
  write('outside/trace/trace.zip', SECRET);
  write(`public/artifacts/${ID}/screenshots/step 1.png`, 'png');
  write(`public/artifacts/${ID}/report.html`, 'report');
  write(`public/artifacts/${ID}/video/run.webm`, 'video');
  write(`public/artifacts/${ID}/trace/trace.zip`, 'trace');
  process.chdir(root);
});

afterEach(() => {
  vi.unstubAllGlobals();
  process.chdir(originalCwd);
  fs.rmSync(root, { recursive: true, force: true });
});

test('saved artifacts are served', async () => {
  for (const [handler, params, body] of [
    [getScreenshot, { executionId: ID, filename: 'step 1.png' }, 'png'],
    [getScreenshots, { executionId: ID, filename: 'step 1.png' }, 'png'],
    [getReport, { executionId: ID }, 'report'],
    [getVideo, { executionId: ID }, 'video'],
    [getTrace, { executionId: ID }, 'trace'],
  ] as const) {
    const response = await call(handler, params);
    expect(response.status).toBe(200);
    expect(await response.text()).toBe(body);
  }
});

for (const [name, handler] of [['screenshot', getScreenshot], ['screenshots', getScreenshots]] as const) {
  test(`${name}: a filename cannot leave the folder`, async () => {
    for (const filename of ['../../../../secret.env', '..\\..\\..\\..\\secret.env', '..', '', 'a\0.png']) {
      const response = await call(handler, { executionId: ID, filename });
      const body = await response.text();
      expect(response.status, JSON.stringify(filename)).toBe(404);
      expect(body).not.toContain(SECRET);
      expect(body).not.toContain(path.basename(root)); // no server paths in errors
    }
  });

  test(`${name}: an execution ID cannot leave the artifacts folder`, async () => {
    write('outside/screenshots/step.png', SECRET);
    for (const executionId of ['../../outside', '..\\..\\outside']) {
      const response = await call(handler, { executionId, filename: 'step.png' });
      expect(response.status, executionId).toBe(404);
    }
  });
}

for (const [name, handler] of [['report', getReport], ['video', getVideo], ['trace', getTrace]] as const) {
  test(`${name}: an execution ID cannot leave the artifacts folder`, async () => {
    for (const executionId of ['../../outside', '..\\..\\outside', '..', '.']) {
      const response = await call(handler, { executionId });
      expect(response.status, executionId).toBe(404);
    }
  });
}

for (const reported of [true, undefined]) {
  test(`a saved run is read from FastAPI, never from the folder (reported: ${reported})`, async () => {
    run.reported = reported;
    const fetched = vi.fn(async (_url: string, _init: RequestInit) => new Response('part', {
      status: 206,
      headers: { 'content-type': 'image/png', 'content-range': 'bytes 0-3/9', 'x-frame-options': 'DENY', 'x-internal': 'no' },
    }));
    vi.stubGlobal('fetch', fetched);
    for (const handler of [getScreenshot, getScreenshots]) {
      const response = await handler(
        new Request('http://localhost/', { headers: { cookie: 'better-auth.session_token=me', range: 'bytes=0-3' } }) as any,
        { params: Promise.resolve({ executionId: ID, filename: 'step 1.png' }) },
      );
      expect(response.status).toBe(206);
      expect(await response.text()).toBe('part');
      expect(response.headers.get('content-range')).toBe('bytes 0-3/9');
      expect(response.headers.get('x-frame-options')).toBe('DENY');
      expect(response.headers.get('x-internal')).toBeNull();
    }
    const [url, init] = fetched.mock.calls[0];
    expect(url).toMatch(new RegExp(`/api/v1/projects/p/executions/${ID}/screenshots/step%201\\.png$`));
    expect(init.headers).toEqual({ cookie: 'better-auth.session_token=me', range: 'bytes=0-3' });
  });
}

test('the video, trace, and report of a saved run come from FastAPI, with their own headers', async () => {
  run.reported = true;
  const fetched = vi.fn(async (_url: string, _init: RequestInit) => new Response('part', {
    status: 206,
    headers: { 'content-range': 'bytes 0-3/9', 'content-security-policy': "script-src 'none'", 'content-disposition': 'attachment' },
  }));
  vi.stubGlobal('fetch', fetched);
  for (const [handler, address] of [[getVideo, 'video'], [getTrace, 'trace'], [getReport, 'html']] as const) {
    const response = await handler(
      new Request('http://localhost/', { headers: { cookie: 'better-auth.session_token=me', range: 'bytes=0-3' } }) as any,
      { params: Promise.resolve({ executionId: ID }) },
    );
    expect(response.status).toBe(206);
    expect(await response.text()).toBe('part');
    expect(response.headers.get('content-security-policy')).toBe("script-src 'none'");
    expect(response.headers.get('content-disposition')).toBe('attachment');
    const [url, init] = fetched.mock.lastCall!;
    expect(url).toMatch(new RegExp(`/api/v1/projects/p/executions/${ID}/${address}$`));
    expect(init.headers).toEqual({ cookie: 'better-auth.session_token=me', range: 'bytes=0-3' });
  }
});

test('a removed screenshot keeps its 410, and a stopped FastAPI answers 503', async () => {
  run.reported = true;
  vi.stubGlobal('fetch', async () => Response.json({ code: 'FILE_EXPIRED', reason: 'age' }, { status: 410 }));
  const removed = await call(getScreenshot, { executionId: ID, filename: 'step 1.png' });
  expect(removed.status).toBe(410);
  expect(await removed.json()).toEqual({ code: 'FILE_EXPIRED', reason: 'age' });

  vi.stubGlobal('fetch', async () => { throw new Error('refused'); });
  vi.spyOn(console, 'error').mockImplementation(() => {});
  expect((await call(getScreenshot, { executionId: ID, filename: 'step 1.png' })).status).toBe(503);
});

for (const [name, list] of [
  ['by path', () => call(getList, { executionId: ID })],
  ['by query', () => getListById(new Request(`http://localhost/?id=${ID}`) as any)],
] as const) {
  test(`a saved run lists the screenshots that still exist (${name})`, async () => {
    run.isKnown = false;
    vi.stubGlobal('fetch', async () => Response.json({
      items: [
        { kind: 'screenshot', file_name: 'step 1.png', state: 'available' },
        { kind: 'screenshot', file_name: 'gone.png', state: 'removed_age' },
      ],
      retention_days: 7,
    }));
    const screenshots = [`/api/artifacts/${ID}/screenshot/step%201.png`];
    expect(await (await list()).json()).toEqual({ executionId: ID, screenshots, allScreenshots: screenshots });
  });

  test(`only a missing run is "not found" (${name})`, async () => {
    run.isKnown = false;
    for (const status of [401, 403, 404, 503]) {
      vi.stubGlobal('fetch', async () => Response.json({ detail: 'no' }, { status }));
      expect((await list()).status).toBe(status);
    }
    vi.stubGlobal('fetch', async () => { throw new Error('refused'); });
    vi.spyOn(console, 'error').mockImplementation(() => {});
    expect((await list()).status).toBe(503);
  });
}
