import { expect, test, vi } from 'vitest';
import type { RunFile, RunFiles } from '../lib/api/executions';
import { fileOfKind, removedNote, removedNoteAt, savedScreenshot, screenshotAt } from '../lib/run-files';

const file = (file_name: string, state: RunFile['state'] = 'available'): RunFile => ({
  kind: 'screenshot', file_name, state, url: null, size_bytes: 1, expires_at: null,
});
const list = (...items: RunFile[]): RunFiles => ({ items, retention_days: 7 });

test('a saved path finds its own name first, then the fixed name of backend runs', () => {
  const files = list(file('error-1.png'), file('failure-screenshot.png'));
  expect(savedScreenshot(files, 'C:\\runs\\error-1.png')?.file_name).toBe('error-1.png');
  expect(savedScreenshot(files, '/runs/test-failed-1.png')?.file_name).toBe('failure-screenshot.png');
  expect(savedScreenshot(files, '/runs/other.png')?.file_name).toBe('failure-screenshot.png');
  expect(savedScreenshot(undefined, '/runs/a.png')).toBeUndefined();
});

test('a run without a saved path, such as one that passed, has its last screenshot', () => {
  const video: RunFile = { ...file('video.webm'), kind: 'video' };
  expect(savedScreenshot(list(file('step-01.png'), file('step-02.png'), video), null)?.file_name).toBe('step-02.png');
  expect(savedScreenshot(list(video), null)).toBeUndefined();
  expect(savedScreenshot(undefined, null)).toBeUndefined();
});

test('an evidence address finds its file', () => {
  expect(screenshotAt(list(file('step 1.png')), '/api/artifacts/id/screenshot/step%201.png')?.file_name).toBe('step 1.png');
  expect(screenshotAt(list(file('step 1.png')), '/api/artifacts/id/screenshot/other.png')).toBeUndefined();
});

test('a kind finds the one file of the run', () => {
  const video: RunFile = { ...file('video.webm', 'removed_age'), kind: 'video' };
  expect(removedNote(list(file('a.png'), video), fileOfKind(list(file('a.png'), video), 'video'))).toBe('Removed after 7 days');
  expect(fileOfKind(list(video), 'trace')).toBeUndefined();
  expect(fileOfKind(undefined, 'video')).toBeUndefined();
});

test('the note says why a file is gone, and nothing when it never existed', () => {
  expect(removedNote(list(), file('a.png', 'removed_age'))).toBe('Removed after 7 days');
  expect(removedNote({ items: [], retention_days: 1 }, file('a.png', 'removed_age'))).toBe('Removed after 1 day');
  expect(removedNote(list(), file('a.png', 'removed_space'))).toBe('Removed early to free space');
  expect(removedNote(list(), file('a.png'))).toBeNull();
  expect(removedNote(list(), undefined)).toBeNull();
});

test('an image that fails to load says why only when it was removed', async () => {
  const answer = (status: number, body: unknown) => vi.stubGlobal('fetch', async () => Response.json(body, { status }));
  answer(410, { code: 'FILE_EXPIRED', reason: 'age', retention_days: 7 });
  expect(await removedNoteAt('/image')).toBe('Removed after 7 days');
  answer(410, { code: 'FILE_EXPIRED', reason: 'space', retention_days: 7 });
  expect(await removedNoteAt('/image')).toBe('Removed early to free space');
  answer(503, { code: 'STORAGE_UNAVAILABLE' });
  expect(await removedNoteAt('/image')).toBeNull();
  vi.stubGlobal('fetch', async () => { throw new TypeError('offline'); });
  expect(await removedNoteAt('/image')).toBeNull();
  vi.unstubAllGlobals();
});
