import { expect, test } from 'vitest';
import type { GoldenMatch } from '../lib/api/test-cases';
import {
  checkGoldenRows, defaultGoldenJql, goldenLines, goldenMatchOf, goldenTone, hasGoldenCases, promoteSummary, replaceWarning,
} from '../lib/golden';

const scored: GoldenMatch = {
  status: 'scored', match_found: true, similarity_percentage: 91, verdict: 'match', reason: 'Same flow.',
  golden_test_case: { id: 'g1', ref_id: 'GD-001', title: 'Login' }, stale: false, scored_at: '2026-12-09T10:00:00Z',
};
const na: GoldenMatch = { ...scored, status: 'na', match_found: false, similarity_percentage: null, verdict: null, golden_test_case: null };

test('the badge is green from 80, amber from 60, red below', () => {
  expect([100, 80, 79.9, 60, 59.9, 0].map(goldenTone))
    .toEqual(['success', 'success', 'warning', 'warning', 'destructive', 'destructive']);
});

test('a test case missing from the comparison is not scored, never a made up score', () => {
  expect(goldenMatchOf({ a: scored }, 'a')).toBe(scored);
  expect(goldenMatchOf({ a: scored }, 'b')).toMatchObject({ status: 'not_scored', similarity_percentage: null });
});

test('the column shows only when the project has golden cases', () => {
  expect(hasGoldenCases(undefined)).toBe(false);
  expect(hasGoldenCases({})).toBe(false);
  expect(hasGoldenCases({ a: na, b: na })).toBe(false);
  expect(hasGoldenCases({ a: na, b: { ...na, status: 'not_scored' } })).toBe(true);
});

// ── Import preview, hand edits, and promote (spec 0023) ─────────────

test('each line of a steps box is one item, with its number or dash taken off', () => {
  expect(goldenLines(['1. Open the page', '2) Sign in', '- Check the title', '', '  '].join('\n'))).toEqual(['Open the page', 'Sign in', 'Check the title']);
});

test('the preview checks rows the way the backend does (AC-4)', () => {
  const row = { ref_id: 'TC-1', title: 'Login', steps: ['Open'], expected_result: 'Signed in' };
  const [ok, empty, duplicate, long] = checkGoldenRows([
    row,
    { ref_id: null, title: ' ', steps: [], expected_result: '' },
    { ...row, ref_id: ' tc-1 ' },
    { ...row, ref_id: null, title: 'x'.repeat(201) },
  ]);
  expect(ok.errors).toEqual([]);
  expect(empty.errors).toEqual(['Title is required', 'At least one step is required', 'Expected result is required']);
  expect(duplicate.errors).toEqual(['Ref id tc-1 is used by an earlier row']);
  expect(long.errors).toEqual(['Title is longer than 200 characters']);
});

test('Replace says what it deletes and adds before it is sent (AC-10)', () => {
  expect(replaceWarning(214, { manual: 12, promote: 30, upload: 172 }, 180))
    .toBe('This deletes 214 golden cases (12 added by hand, 30 promoted) and adds 180.');
  expect(replaceWarning(1, {}, 3)).toBe('This deletes 1 golden case and adds 3.');
});

test('the promote toast counts each outcome and names why cases were skipped (AC-14)', () => {
  expect(promoteSummary({ promoted: 2, refreshed: 1, skipped: [{ reason: 'not approved' }, { reason: 'not approved' }] }))
    .toBe('Golden cases: 2 promoted, 1 refreshed, 2 skipped (not approved)');
  expect(promoteSummary({ promoted: 0, refreshed: 0, skipped: [{ reason: 'test case not found' }] }))
    .toBe('Golden cases: 0 promoted, 0 refreshed, 1 skipped (test case not found)');
});

test('the Jira query starts from the project key, or empty without one (AC-8)', () => {
  expect(defaultGoldenJql(' QA ')).toBe('project = QA AND issuetype = Test');
  expect(defaultGoldenJql(null)).toBe('');
});
