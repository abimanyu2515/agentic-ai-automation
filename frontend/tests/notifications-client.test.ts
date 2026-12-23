import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { subscribeSignupNotifications } from '../lib/api/notifications';

class FakeSource {
  static all: FakeSource[] = [];
  onopen = () => {};
  onerror = () => {};
  onmessage = (_: { data: string }) => {};
  closed = false;
  constructor(public url: string) {
    FakeSource.all.push(this);
  }
  close() {
    this.closed = true;
  }
  say(data: string) {
    this.onmessage({ data });
  }
}

beforeEach(() => {
  FakeSource.all = [];
  vi.stubGlobal('EventSource', FakeSource);
});
afterEach(() => {
  vi.unstubAllGlobals();
});

test('sign up notifications stream from the authenticated endpoint and ignore malformed events', () => {
  const received: unknown[] = [];
  const stream = subscribeSignupNotifications((notification) => received.push(notification));
  expect(FakeSource.all).toHaveLength(1);
  expect(FakeSource.all[0].url).toBe('/api/notifications/stream');

  const source = FakeSource.all[0];
  source.onopen();
  source.say('not json');
  source.say(JSON.stringify({ id: 1, name: 'Pat', email: 'pat@example.com', createdAt: '2026-12-23T12:00:00.000Z' }));
  source.say(JSON.stringify({ id: 'n-1', name: null, email: 'pat@example.com', createdAt: '2026-12-23T12:00:00.000Z' }));
  expect(received).toEqual([
    { id: 'n-1', name: null, email: 'pat@example.com', createdAt: '2026-12-23T12:00:00.000Z' },
  ]);

  source.onerror();
  expect(source.closed).toBe(true);
  stream.close();
  expect(FakeSource.all).toHaveLength(1);
});
