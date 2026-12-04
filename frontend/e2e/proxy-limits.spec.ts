import * as http from 'http';
import { expect, test } from '@playwright/test';

// What the /api/v1 rewrite must survive (spec 0014, AC-18): a slow answer, a big
// upload, and a stream. A stub stands in for FastAPI. The rewrite address is
// fixed when the app is built, so build and start the app for the stub first:
//   BACKEND_URL=http://127.0.0.1:8199 pnpm build
//   BACKEND_URL=http://127.0.0.1:8199 pnpm start -p 3199
//   E2E_STUBBED_URL=http://localhost:3199 pnpm test:e2e proxy-limits.spec.ts
// Then run `pnpm build` again without BACKEND_URL.
const APP = process.env.E2E_STUBBED_URL;
const UPLOAD_BYTES = 15 * 1024 * 1024;

test.skip(!APP, 'Needs an app built for the stub, see the comment above');
test.describe.configure({ mode: 'serial' });
test.setTimeout(120_000);

let stub: http.Server;
test.beforeAll(async () => {
  stub = http.createServer((request, response) => {
    if (request.url === '/api/v1/slow') {
      setTimeout(() => response.end('done'), 60_000);
    } else if (request.url === '/api/v1/upload') {
      let bytes = 0;
      request.on('data', (chunk) => (bytes += chunk.length));
      request.on('end', () => response.end(String(bytes)));
    } else if (request.url === '/api/v1/events') {
      response.writeHead(200, { 'Content-Type': 'text/event-stream' });
      let sent = 0;
      const timer = setInterval(() => {
        response.write(`data: ${sent}\n\n`);
        if (++sent === 4) {
          clearInterval(timer);
          response.end();
        }
      }, 1000);
    } else {
      response.writeHead(404).end();
    }
  });
  await new Promise<void>((resolve) => stub.listen(8199, '127.0.0.1', resolve));
});
test.afterAll(() => {
  stub?.close();
});

test('an answer after 60 seconds arrives', async () => {
  const response = await fetch(`${APP}/api/v1/slow`);
  expect(response.status).toBe(200);
  expect(await response.text()).toBe('done');
});

test('a 15 MB upload arrives whole', async () => {
  const response = await fetch(`${APP}/api/v1/upload`, { method: 'POST', body: new Uint8Array(UPLOAD_BYTES) });
  expect(await response.text()).toBe(String(UPLOAD_BYTES));
});

test('stream events arrive one by one', async () => {
  const response = await fetch(`${APP}/api/v1/events`, { headers: { 'Accept-Encoding': 'gzip' } });
  const times: number[] = [];
  const reader = response.body!.getReader();
  while (!(await reader.read()).done) times.push(Date.now());
  expect(times).toHaveLength(4);
  for (let i = 1; i < times.length; i++) {
    expect(times[i] - times[i - 1]).toBeGreaterThan(700);
  }
});
