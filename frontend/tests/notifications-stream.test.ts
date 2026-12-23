import { afterEach, describe, expect, test, vi } from 'vitest';
import { NextRequest } from 'next/server';

const { guardDecider } = vi.hoisted(() => ({ guardDecider: vi.fn() }));
vi.mock('@/lib/server/run-guard', () => ({ guardDecider }));

import { GET } from '../app/api/notifications/stream/route';
import { publishSignupNotification } from '../lib/server/signup-notifications';

afterEach(() => {
  vi.clearAllMocks();
});

function nextChunk(reader: ReadableStreamDefaultReader<Uint8Array>): Promise<string> {
  return Promise.race([
    reader.read().then(({ value }) => new TextDecoder().decode(value)),
    new Promise<string>((_, reject) => setTimeout(() => reject(new Error('stream timed out')), 1000)),
  ]);
}

describe('sign up notifications stream', () => {
  test('refuses callers who are not an approved, active Admin or Superadmin', async () => {
    guardDecider.mockResolvedValue({
      ok: false,
      response: Response.json({ error: 'Only an approved, active Admin or Superadmin may use this' }, { status: 403 }),
    });
    const response = await GET(new NextRequest('http://localhost:3000/api/notifications/stream'));
    expect(response.status).toBe(403);
    expect(response.headers.get('Content-Type')).toContain('application/json');
  });

  test('streams new requests as server sent events and cleans up when closed', async () => {
    guardDecider.mockResolvedValue({ ok: true, userId: 'admin-1' });
    const abort = new AbortController();
    const response = await GET(new NextRequest('http://localhost:3000/api/notifications/stream', { signal: abort.signal }));
    expect(response.status).toBe(200);
    expect(response.headers.get('Content-Type')).toBe('text/event-stream');
    expect(response.headers.get('Cache-Control')).toBe('no-cache, no-transform');

    const reader = response.body!.getReader();
    const connected = await nextChunk(reader);
    expect(connected).toBe(': connected\n\n');

    publishSignupNotification({ name: 'Pat', email: 'pat@example.com', createdAt: '2026-12-23T12:00:00.000Z' });
    const event = await nextChunk(reader);
    expect(event).toMatch(/^data: /);
    const notification = JSON.parse(event.slice('data: '.length));
    expect(notification).toMatchObject({ name: 'Pat', email: 'pat@example.com', createdAt: '2026-12-23T12:00:00.000Z' });

    abort.abort();
    await reader.cancel().catch(() => {});
  });
});
