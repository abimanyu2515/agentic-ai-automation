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

/** A cell as plain text. Objects show as JSON, missing values as nothing. */
export const cellText = (value: unknown) =>
  value === null || value === undefined ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value);
