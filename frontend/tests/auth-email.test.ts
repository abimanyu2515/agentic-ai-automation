import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { emails, sendEmail } from '../lib/auth/email';

const server = vi.fn();

beforeEach(() => {
  vi.stubGlobal('fetch', server);
  vi.stubEnv('WORKSPACE_WEBHOOK_SECRET', 'workspace-secret');
  vi.stubEnv('BACKEND_URL', 'http://127.0.0.1:8000');
  vi.stubEnv('NODE_ENV', 'test');
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
  server.mockReset();
});

test('auth emails go through the backend internal SMTP route with the workspace secret', async () => {
  server.mockResolvedValue(Response.json({ status: 'sent' }));
  await sendEmail('pat@example.com', 'Confirm your email address', 'Confirm with this link: http://app/verify?token=t', 'http://app/verify?token=t');

  expect(server).toHaveBeenCalledTimes(1);
  const [url, init] = server.mock.calls[0];
  expect(url).toBe('http://127.0.0.1:8000/api/v1/internal/email');
  expect(init.method).toBe('POST');
  expect(init.headers).toMatchObject({
    'Content-Type': 'application/json',
    'X-Webhook-Secret': 'workspace-secret',
  });
  expect(JSON.parse(init.body)).toEqual({
    to: ['pat@example.com'],
    subject: 'Confirm your email address',
    text: 'Confirm with this link: http://app/verify?token=t',
  });
});

test('a dev server without SMTP secret prints the link, while production prints neither link nor address', async () => {
  const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
  vi.stubEnv('WORKSPACE_WEBHOOK_SECRET', '');
  await sendEmail('pat@example.com', 'Confirm your email address', 'text', 'http://app/verify?token=t');
  expect(warn).toHaveBeenCalledTimes(1);
  expect(warn.mock.calls[0][0]).toContain('http://app/verify?token=t');
  expect(warn.mock.calls[0][0]).not.toContain('pat@example.com');

  warn.mockClear();
  vi.stubEnv('NODE_ENV', 'production');
  await sendEmail('pat@example.com', 'Confirm your email address', 'text', 'http://app/verify?token=t');
  expect(warn.mock.calls[0][0]).not.toContain('http://app/verify?token=t');
  expect(warn.mock.calls[0][0]).not.toContain('pat@example.com');
});

test('unconfigured and unreachable backends fall back without logging keys or addresses', async () => {
  const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
  server.mockResolvedValue(Response.json({ detail: 'Email is not configured' }, { status: 503 }));
  await sendEmail('pat@example.com', 'Confirm your email address', 'text', 'http://app/verify?token=t');
  expect(warn.mock.calls[0][0]).toContain('SMTP is not configured');
  expect(warn.mock.calls[0][0]).toContain('http://app/verify?token=t');
  expect(warn.mock.calls[0][0]).not.toContain('pat@example.com');

  warn.mockClear();
  server.mockRejectedValue(new TypeError('fetch failed'));
  await sendEmail('pat@example.com', 'Reset your password', 'text', 'http://app/reset?token=t');
  expect(warn.mock.calls[0][0]).toContain('backend unreachable (TypeError)');
  expect(warn.mock.calls[0][0]).not.toContain('workspace-secret');
  expect(warn.mock.calls[0][0]).not.toContain('pat@example.com');
});

test('an unexpected backend answer logs only the status and subject', async () => {
  const error = vi.spyOn(console, 'error').mockImplementation(() => {});
  vi.stubEnv('NODE_ENV', 'production');
  server.mockResolvedValue(Response.json({ detail: 'pat@example.com secret-token' }, { status: 500 }));
  await sendEmail('pat@example.com', 'Confirm your email address', 'text', 'http://app/verify?token=secret-token');
  expect(error).toHaveBeenCalledTimes(1);
  expect(error.mock.calls[0][0]).toBe('[auth] Email not sent (Confirm your email address): HTTP 500');
  expect(error.mock.calls[0][0]).not.toContain('workspace-secret');
  expect(error.mock.calls[0][0]).not.toContain('pat@example.com');
  expect(error.mock.calls[0][0]).not.toContain('secret-token');
});

test('the email templates include the link and the request details', () => {
  const [subject, text] = emails.newRequest({ name: 'Pat', email: 'pat@example.com' }, 'http://app/settings/users');
  expect(subject).toBe('New sign up request');
  expect(text).toContain('Pat (pat@example.com)');
  expect(text).toContain('http://app/settings/users');
});
