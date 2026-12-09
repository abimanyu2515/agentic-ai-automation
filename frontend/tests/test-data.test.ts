import { describe, expect, it, test } from 'vitest';
import type { TestDataResult } from '../lib/api/test-data';
import { cellText, checkTestCaseData, summarizeTestData } from '../lib/test-data';

const ids = Array.from({ length: 20 }, (_, index) => `tc-${index}`);
const rows = Array.from({ length: 20 }, (_, index) => ({ email: `user${index}@example.com`, valid: index % 2 === 0 }));
const result = (change: Partial<TestDataResult['test_data_report']> = {}, caseIds = ids): TestDataResult => ({
  test_case_ids: caseIds,
  test_data_report: {
    sample_dataset: { header: ['email', 'valid'], rows, csv_text: 'email,valid\n' },
    coverage_summary: { positive_cases: 12, negative_cases: 5, boundary_cases: 3 },
    context_understood: { assumptions_and_questions: ['Emails are unique.'] },
    ...change,
  },
});

test('a full answer gives its columns, rows, counts, and assumptions', () => {
  expect(summarizeTestData(result())).toMatchObject({
    columns: ['email', 'valid'], csv: 'email,valid\n', positive: 12, negative: 5, boundary: 3, assumptions: ['Emails are unique.'],
  });
});

test('it counts the test cases that wait for review, and none when the backend does not say (spec 0015, AC-10)', () => {
  expect(summarizeTestData({ ...result(), needs_review_ids: ['tc-1', 'tc-2'] }).waiting).toBe(2);
  expect(summarizeTestData(result()).waiting).toBe(0);
});

test('without a header the columns come from the first row, and missing counts are 0', () => {
  const summary = summarizeTestData(result({ sample_dataset: { rows }, coverage_summary: undefined, context_understood: { assumptions: ['Old key'] } }));
  expect(summary.columns).toEqual(['email', 'valid']);
  expect([summary.positive, summary.negative, summary.boundary]).toEqual([0, 0, 0]);
  expect(summary.assumptions).toEqual(['Old key']);
});

test('an answer with the wrong number of test cases or rows is refused', () => {
  expect(() => summarizeTestData(result({}, ids.slice(1)))).toThrow('Expected 20 test cases for this run, received 19.');
  expect(() => summarizeTestData(result({ sample_dataset: { rows: rows.slice(2) } }))).toThrow('received 18');
});

test('cells show as plain text', () => {
  expect([cellText(null), cellText(undefined), cellText(false), cellText({ a: 1 })]).toEqual(['', '', 'false', '{"a":1}']);
});

describe('the data of one test case (task 13 parity)', () => {
  const rows = (n: number, same = false) =>
    Array.from({ length: n }, (_, i) => ({ test_data_id: `TD-${i}`, test_type: 'positive', email: same ? 'a@b.c' : `user${i}@b.c` }));
  const answer = (ids: string[], data: Record<string, unknown>[]) => ({ test_case_ids: ids, test_data_report: { sample_dataset: { rows: data } } });

  it('accepts 20 different rows for this test case only', () => {
    expect(() => checkTestCaseData(answer(['tc'], rows(20)), 'tc')).not.toThrow();
  });

  it('refuses another test case, or more than one', () => {
    expect(() => checkTestCaseData(answer(['other'], rows(20)), 'tc')).toThrow('this test case only');
    expect(() => checkTestCaseData(answer(['tc', 'other'], rows(20)), 'tc')).toThrow('this test case only');
  });

  it('refuses a short answer, and rows whose input repeats even when their labels differ', () => {
    expect(() => checkTestCaseData(answer(['tc'], rows(19)), 'tc')).toThrow('20 different data sets');
    expect(() => checkTestCaseData(answer(['tc'], rows(20, true)), 'tc')).toThrow('20 different data sets');
  });

  it('reads the input whatever the key order', () => {
    const data = rows(20);
    data[1] = { email: data[0].email, test_type: 'negative', test_data_id: 'TD-x' };
    expect(() => checkTestCaseData(answer(['tc'], data), 'tc')).toThrow('20 different data sets');
  });
});
