import * as fs from 'fs';
import * as path from 'path';
import { NextRequest } from 'next/server';
import { expect, test } from 'vitest';
import * as guard from '../proxy';

// /api/execute runs any script, so the app must only answer its own pages on this machine.
const call = (method: string, headers: Record<string, string>, address = '/api/status') =>
  guard.proxy(new NextRequest(`http://localhost:3000${address}`, { method, headers }));
const send = (method: string, headers: Record<string, string>) => call(method, headers).status;

const page = (address: string, { host = 'localhost:3000', signedIn = true } = {}) =>
  call('GET', { host, ...(signedIn ? { cookie: 'better-auth.session_token=token.sig' } : {}) }, address);

test('the app pages and local tools are let through', () => {
  for (const host of ['localhost:3000', '127.0.0.1:3000', 'localhost:3100', 'localhost']) {
    expect(send('GET', { host }), host).toBe(200);
    expect(send('POST', { host, origin: `http://${host}` }), host).toBe(200);
    expect(send('POST', { host }), host).toBe(200);
  }
  // The old UI on port 8000 checks that the workspace is up with a plain GET.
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

test('evidence has no static address, however it is spelled', () => {
  for (const address of [
    '/artifacts/1/report.html', '/%61rtifacts/1/report.html', '/Artifacts/1/report.html',
    '/artifacts%2F1%2Freport.html', '//artifacts/1/report.html', '/artifacts%5C1%5Creport.html', '/artifacts',
  ]) {
    expect(page(address).status, address).toBe(404);
  }
  expect(page('/%').status).toBe(400);
  expect(page('/icon.svg').status).toBe(200);
});

test('a page without a login goes to the login page and back', () => {
  const response = page('/projects/1/workspace?test_case_id=2', { signedIn: false });
  expect(response.status).toBe(307);
  expect(response.headers.get('location')).toBe(
    'http://localhost:3000/login?next=%2Fprojects%2F1%2Fworkspace%3Ftest_case_id%3D2',
  );
  for (const open of ['/login', '/signup', '/forgot-password', '/reset-password', '/verify-email', '/pending']) {
    expect(page(open, { signedIn: false }).status, open).toBe(200);
  }
  expect(call('GET', { host: 'localhost:3000' }, '/api/auth/get-session').status).toBe(200);
  expect(page('/projects/1/workspace').status).toBe(200);
  expect(call('GET', { host: 'localhost:3000' }, '/api/v1/projects').status).toBe(200); // FastAPI answers 401 itself
});

test('pages on 127.0.0.1 move to localhost, and API requests do not', () => {
  const response = page('/projects/1/workspace?a=b', { host: '127.0.0.1:3000' });
  // Not a Location: Next.js would cut it down to its path, and the page would loop.
  expect(response.headers.get('location')).toBeNull();
  expect(response.headers.get('refresh')).toBe('0;url=http://localhost:3000/projects/1/workspace?a=b');
  expect(send('GET', { host: '127.0.0.1:3000' })).toBe(200);
});

test('the guard covers every route, and the server listens on this machine only', () => {
  expect('config' in guard).toBe(false); // a matcher would leave routes out
  const { scripts } = JSON.parse(fs.readFileSync(path.join(__dirname, '../package.json'), 'utf8'));
  for (const name of ['dev', 'start']) {
    expect(scripts[name], name).toContain('--hostname 127.0.0.1');
  }
});
