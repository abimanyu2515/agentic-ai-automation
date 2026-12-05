import { api } from './client';

/** What the TestDataAgent made for one requirement. Every part may be missing. */
export interface TestDataReport {
  sample_dataset?: {
    header?: string[];
    rows?: Record<string, unknown>[];
    csv_text?: string;
  };
  coverage_summary?: {
    positive_cases?: number;
    negative_cases?: number;
    boundary_cases?: number;
  };
  context_understood?: {
    assumptions_and_questions?: string[];
    assumptions?: string[];
  };
}

export interface TestDataResult {
  test_data_report: TestDataReport;
  test_case_ids: string[];
}

/** 20 test data rows, and one approved test case for each, without scripts. May take minutes. */
export const generateTestDataCases = (projectId: string, requirementId: string, activityId: string) =>
  api<TestDataResult>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/requirements/${encodeURIComponent(requirementId)}`
      + '/generate-testdata-tests?generate_scripts=false',
    { method: 'POST', headers: { 'X-Activity-Id': activityId } },
  );
