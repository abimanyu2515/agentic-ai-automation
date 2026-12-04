import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { GET as getReport } from '../playwrightt/app/api/artifacts/[executionId]/report/route';
import { GET as getScreenshot } from '../playwrightt/app/api/artifacts/[executionId]/screenshot/[filename]/route';
import { GET as getScreenshots } from '../playwrightt/app/api/artifacts/[executionId]/screenshots/[filename]/route';
import { GET as getTrace } from '../playwrightt/app/api/artifacts/[executionId]/trace/route';
import { GET as getVideo } from '../playwrightt/app/api/artifacts/[executionId]/video/route';

// The workspace artifact routes must only serve files from the execution's own
// folder. Calls the handlers directly, so no server or backend is needed:
//   npx playwright test e2e/workspace-artifact-routes.spec.ts --project=chromium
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

test.beforeEach(() => {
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

test.afterEach(() => {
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
