import { expect, test } from 'vitest';
import { goldenMatchOf, goldenTone } from '../lib/golden';

test('the badge is green from 80, amber from 60, red below', () => {
  expect([100, 80, 79.9, 60, 59.9, 0].map(goldenTone))
    .toEqual(['success', 'success', 'warning', 'warning', 'destructive', 'destructive']);
});

test('a test case missing from the comparison has no match', () => {
  const found = {
    match_found: true as const, similarity_percentage: 91.2, title_similarity: 90, steps_similarity: 92, expected_result_similarity: 90,
    golden_test_case: { ref_id: 'TC-1', title: 'Login' },
  };
  expect(goldenMatchOf({ a: found }, 'a')).toBe(found);
  expect(goldenMatchOf({ a: found }, 'b')).toEqual({ match_found: false, similarity_percentage: 0 });
});
