import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { type StreamState, openRunStream } from '../lib/api/stream';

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
  say(message: unknown) {
    this.onmessage({ data: JSON.stringify(message) });
  }
}
const last = () => FakeSource.all[FakeSource.all.length - 1];

const server = vi.fn();
let states: StreamState[];
let messages: unknown[];
const open = () =>
  openRunStream('run', { onMessage: (message) => messages.push(message), onState: (state) => states.push(state) });

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal('EventSource', FakeSource);
  vi.stubGlobal('fetch', server);
  server.mockImplementation(async () => Response.json({}));
  FakeSource.all = [];
  states = [];
  messages = [];
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test('a dropped stream checks the login and opens again', async () => {
  open();
  last().onopen();
  last().onerror();
  expect(FakeSource.all[0].closed).toBe(true); // no reconnect by the browser
  await vi.advanceTimersByTimeAsync(1000);
  expect(server).toHaveBeenCalledWith('/api/v1/auth/me', expect.anything());
  expect(FakeSource.all).toHaveLength(2);
  last().onopen();
  expect(states).toEqual(['live', 'reconnecting', 'live']);
});

test('it gives up after three tries, 1, 3, and 10 seconds apart', async () => {
  open();
  for (const wait of [1000, 3000, 10_000]) {
    const before = FakeSource.all.length;
    last().onerror();
    await vi.advanceTimersByTimeAsync(wait - 1);
    expect(FakeSource.all).toHaveLength(before);
    await vi.advanceTimersByTimeAsync(1);
    expect(FakeSource.all).toHaveLength(before + 1);
  }
  last().onerror();
  await vi.advanceTimersByTimeAsync(60_000);
  expect(FakeSource.all).toHaveLength(4);
  expect(states.at(-1)).toBe('stopped');
});

test('a login that ended stops the tries', async () => {
  server.mockImplementation(async () => Response.json({}, { status: 401 }));
  open();
  last().onerror();
  await vi.advanceTimersByTimeAsync(60_000);
  expect(FakeSource.all).toHaveLength(1);
  expect(states).toEqual(['reconnecting', 'stopped']);
});

test('after the end of a run it does not open again', async () => {
  for (const end of [{ type: 'complete', data: {} }, { type: 'error', data: {} }, { metadata: { status: 'failed' } }]) {
    states = [];
    open();
    const source = last();
    source.say({ metadata: { status: 'running' } });
    expect(source.closed).toBe(false);
    source.say(end);
    source.onerror();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(last()).toBe(source);
    expect(source.closed).toBe(true);
    expect(states).toEqual(['ended']);
  }
});

test('leaving the page closes it for good', async () => {
  const stream = open();
  last().onerror();
  stream.close();
  await vi.advanceTimersByTimeAsync(60_000);
  expect(FakeSource.all).toHaveLength(1);
});
