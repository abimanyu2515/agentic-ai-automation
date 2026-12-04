import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import * as guard from '../playwrightt/proxy';

// The workspace has no login and /api/execute runs any script, so it must only
// answer its own pages on this machine. Calls the proxy directly, so no server
// or backend is needed:
//   npx playwright test e2e/workspace-local-only.spec.ts --project=chromium
const send = (method: string, headers: Record<string, string>) =>
  guard.proxy({ method, headers: new Headers(headers) } as any).status;

test('the workspace pages and local tools are let through', () => {
  for (const host of ['localhost:3000', '127.0.0.1:3000', 'localhost:3100', 'localhost']) {
    expect(send('GET', { host }), host).toBe(200);
    expect(send('POST', { host, origin: `http://${host}` }), host).toBe(200);
    expect(send('POST', { host }), host).toBe(200);
  }
  // The main UI on port 8000 checks that the workspace is up with a plain GET.
  expect(send('GET', { host: 'localhost:3000', origin: 'http://localhost:8000' })).toBe(200);
});

test('any other host name is refused, for reads too', () => {
  for (const host of ['evil.example:3000', '192.168.1.20:3000', 'localhost.evil.example', '127.0.0.1.evil.example:3000', 'evil.example/localhost', '']) {
    expect(send('GET', { host }), host).toBe(403);
    expect(send('POST', { host, origin: `http://${host}` }), host).toBe(403);
  }
});

test('another website cannot send a write', () => {
  const host = 'localhost:3000';
  for (const method of ['POST', 'PUT', 'PATCH', 'DELETE']) {
    for (const origin of ['https://evil.example', 'http://localhost:8000', 'http://localhost:3000.evil.example', 'null', '']) {
      expect(send(method, { host, origin }), `${method} from ${origin}`).toBe(403);
    }
  }
});

test('the guard covers every route, and the server listens on this machine only', () => {
  expect('config' in guard).toBe(false); // a matcher would leave routes out
  const { scripts } = JSON.parse(fs.readFileSync(path.join(__dirname, '../playwrightt/package.json'), 'utf8'));
  for (const name of ['dev', 'start']) {
    expect(scripts[name], name).toContain('--hostname 127.0.0.1');
  }
});
