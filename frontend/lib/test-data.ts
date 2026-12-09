import type { TestDataResult } from '@/lib/api/test-data';

/** The TestDataAgent always makes this many rows and test cases. */
export const TEST_DATA_ROWS = 20;

export interface TestDataSummary {
  columns: string[];
  rows: Record<string, unknown>[];
  csv: string;
  positive: number;
  negative: number;
  boundary: number;
  assumptions: string[];
  /** How many of the test cases wait for review before they can run (spec 0015, AC-10). */
  waiting: number;
}

const count = (value: unknown) => (Number.isFinite(Number(value)) ? Number(value) : 0);

/** Reads the answer as the old view did, and refuses one with the wrong number of rows or test cases. */
export function summarizeTestData({ test_data_report: report, test_case_ids: ids, needs_review_ids: waiting = [] }: TestDataResult): TestDataSummary {
  if (ids.length !== TEST_DATA_ROWS) {
    throw new Error(`Expected ${TEST_DATA_ROWS} test cases for this run, received ${ids.length}.`);
  }
  const dataset = report?.sample_dataset ?? {};
  const rows = Array.isArray(dataset.rows) ? dataset.rows : [];
  if (rows.length !== TEST_DATA_ROWS) {
    throw new Error(`Expected ${TEST_DATA_ROWS} generated test data records, received ${rows.length}.`);
  }
  const coverage = report.coverage_summary ?? {};
  const context = report.context_understood ?? {};
  return {
    columns: Array.isArray(dataset.header) && dataset.header.length ? dataset.header.map(String) : Object.keys(rows[0] ?? {}),
    rows,
    csv: dataset.csv_text ?? '',
    positive: count(coverage.positive_cases),
    negative: count(coverage.negative_cases),
    boundary: count(coverage.boundary_cases),
    assumptions: context.assumptions_and_questions ?? context.assumptions ?? [],
    waiting: waiting.length,
  };
}

// Columns that describe a row rather than hold its input (as the old view read them).
const ROW_LABELS = new Set(['test_data_id', 'targeted_validation_rule', 'expected_result', 'test_type']);

/** The input of a row, as text that is the same for two rows with the same input, whatever the key order. */
function inputOf(row: Record<string, unknown>): string {
  return JSON.stringify(Object.entries(row).filter(([key]) => !ROW_LABELS.has(key)).sort(([a], [b]) => a.localeCompare(b)));
}

/**
 * Refuses the answer of **Generate test data** on one test case unless it is for that test case
 * only and holds 20 rows with 20 different inputs, as the old view did.
 */
export function checkTestCaseData({ test_data_report: report, test_case_ids: ids }: TestDataResult, testCaseId: string): void {
  if (ids.length !== 1 || ids[0] !== testCaseId) throw new Error('The server did not return data for this test case only.');
  const rows = Array.isArray(report?.sample_dataset?.rows) ? report.sample_dataset.rows : [];
  if (rows.length !== TEST_DATA_ROWS || new Set(rows.map(inputOf)).size !== TEST_DATA_ROWS) {
    throw new Error(`The server did not return ${TEST_DATA_ROWS} different data sets for this test case.`);
  }
}

/** A cell as plain text. Objects show as JSON, missing values as nothing. */
export const cellText = (value: unknown) =>
  value === null || value === undefined ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value);
