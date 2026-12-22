import { expect, test } from 'vitest';
import { activityLink, feedEntries, relativeTime } from '../lib/activity-feed';
import type { ActivityItem } from '../lib/api/activity';

// The dashboard Activity card (spec dashboard-activity-feed).

const item = (over: Partial<ActivityItem> = {}): ActivityItem => ({
  id: 'a1',
  timestamp: '2026-12-21T10:00:00Z',
  category: 'runs',
  summary: 'Run of US01-TC01 passed in 12 s',
  outcome: 'passed',
  actor: { kind: 'user', name: 'Ana' },
  project: { id: 'p1', name: 'Shop' },
  record: { type: 'execution', id: 'e1', requirement_id: null },
  ...over,
});

const record = (type: string, id: string | null = 'r1', requirement_id: string | null = null) => ({ type, id, requirement_id });

// covers: AC-8
test('each record type opens its page, and no record is plain text', () => {
  expect(activityLink(item())).toBe('/projects/p1/executions/e1');
  expect(activityLink(item({ record: record('batch_run', 'b1') }))).toBe('/projects/p1/batches/b1');
  expect(activityLink(item({ record: record('requirement') }))).toBe('/projects/p1/requirements');
  expect(activityLink(item({ record: record('scenario', null, 'q1') }))).toBe('/projects/p1/scenarios?requirement=q1');
  expect(activityLink(item({ record: record('test_case', 't1', 'q1') }))).toBe('/projects/p1/test-cases?requirement=q1');
  expect(activityLink(item({ record: record('test_case', 't1') }))).toBe('/projects/p1/test-cases');
  expect(activityLink(item({ record: record('bug_report', 'g1') }))).toBe('/projects/p1/bugs?report=g1');
  expect(activityLink(item({ record: record('object_repository', null) }))).toBe('/projects/p1/object-repository');
  expect(activityLink(item({ record: null }))).toBeNull();
  expect(activityLink(item({ record: record('something_new') }))).toBeNull();
});

// covers: AC-6
test('loaded pages flatten in order and an entry shows once', () => {
  const pages = [
    { items: [item({ id: 'a' }), item({ id: 'b' })], next_cursor: 'c1' },
    { items: [item({ id: 'b' }), item({ id: 'c' })], next_cursor: null },
  ];
  expect(feedEntries(pages).map((entry) => entry.id)).toEqual(['a', 'b', 'c']);
  expect(feedEntries(undefined)).toEqual([]);
});

// covers: AC-3
test('times read relative to now', () => {
  const now = Date.parse('2026-12-21T10:05:00Z');
  expect(relativeTime('2026-12-21T10:00:00Z', now, 'en')).toBe('5 minutes ago');
  expect(relativeTime('2026-12-21T10:04:30Z', now, 'en')).toBe('just now');
  expect(relativeTime('2026-12-21T07:05:00Z', now, 'en')).toBe('3 hours ago');
  expect(relativeTime('2026-12-20T10:05:00Z', now, 'en')).toBe('yesterday');
});
