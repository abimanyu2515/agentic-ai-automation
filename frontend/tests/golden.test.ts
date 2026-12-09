import { expect, test } from 'vitest';
import type { GoldenMatch } from '../lib/api/test-cases';
import { goldenMatchOf, goldenTone, hasGoldenCases } from '../lib/golden';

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
