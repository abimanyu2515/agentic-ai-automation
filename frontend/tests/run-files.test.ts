import { expect, test } from 'vitest';
import type { RunFile, RunFiles } from '../lib/api/executions';
import { removedNote, savedScreenshot, screenshotAt } from '../lib/run-files';

const file = (file_name: string, state: RunFile['state'] = 'available'): RunFile => ({
  kind: 'screenshot', file_name, state, url: null, size_bytes: 1, expires_at: null,
});
const list = (...items: RunFile[]): RunFiles => ({ items, retention_days: 7 });

test('a saved path finds its own name first, then the fixed name of backend runs', () => {
  const files = list(file('error-1.png'), file('failure-screenshot.png'));
  expect(savedScreenshot(files, 'C:\\runs\\error-1.png')?.file_name).toBe('error-1.png');
  expect(savedScreenshot(files, '/runs/test-failed-1.png')?.file_name).toBe('failure-screenshot.png');
  expect(savedScreenshot(files, null)).toBeUndefined();
  expect(savedScreenshot(undefined, '/runs/a.png')).toBeUndefined();
});

test('an evidence address finds its file', () => {
  expect(screenshotAt(list(file('step 1.png')), '/api/artifacts/id/screenshot/step%201.png')?.file_name).toBe('step 1.png');
  expect(screenshotAt(list(file('step 1.png')), '/api/artifacts/id/screenshot/other.png')).toBeUndefined();
});

test('the note says why a file is gone, and nothing when it never existed', () => {
  expect(removedNote(list(), file('a.png', 'removed_age'))).toBe('Removed after 7 days');
  expect(removedNote({ items: [], retention_days: 1 }, file('a.png', 'removed_age'))).toBe('Removed after 1 day');
  expect(removedNote(list(), file('a.png', 'removed_space'))).toBe('Removed early to free space');
  expect(removedNote(list(), file('a.png'))).toBeNull();
  expect(removedNote(list(), undefined)).toBeNull();
});
