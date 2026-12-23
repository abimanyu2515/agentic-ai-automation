import type { TestDataResult } from './test-data';
import type { ProvenanceMap } from '@/lib/ai-provenance';
import type { QualityReport } from '@/lib/quality';
import { ApiError, api } from './client';

export type EvaluationStatus = 'pending' | 'approved' | 'needs_review' | 'rejected';
export type ScriptValidationStatus = 'unverified' | 'running' | 'validated' | 'failed';
export type HealDecision = 'accept' | 'reject' | 'revert';

/** One script repair from the failure analysis (spec 0011). */
export interface ScriptHeal {
  id: string;
  test_case_id: string;
  status: 'applied' | 'suggested' | 'accepted' | 'rejected' | 'reverted' | string;
  old_script: string;
  new_script: string;
  rca_category: string;
  root_cause_summary: string;
  failing_step: string | null;
  reason: string;
  execution_id: string | null;
  created_at: string;
  decided_by: string | null;
  decided_at: string | null;
  /** `new_script` and `old_script` (spec 0017). */
  ai_provenance?: ProvenanceMap;
}

export interface TestCase {
  id: string;
  scenario_id: string;
  test_case_ref_id: string | null;
  title: string;
  preconditions: string[];
  steps: string[];
  expected_result: string;
  priority: string;
  /** The result of its last run. */
  status: string;
  confidence: number;
  evaluation_status: EvaluationStatus;
  evaluation_reason: string | null;
  playwright_script: string | null;
  script_validation_status: ScriptValidationStatus;
  script_validation_attempts: number;
  script_validation_completed_at: string | null;
  script_validation_diagnostic: string | null;
  jira_issue_key: string | null;
  jira_issue_url: string | null;
  jira_sync_status: string | null;
  test_data_sets: Record<string, string>[];
  latest_script_heal: ScriptHeal | null;
  /** Runs of this test case save a video. Off by default. */
  record_video: boolean;
  /** Who approved it and when (spec 0015). Approvals from before then may have no name. */
  reviewer?: string | null;
  approved_at?: string | null;
  /** `steps`, `test_data`, and `script` (spec 0017). */
  ai_provenance?: ProvenanceMap;
  /** The quality check before review, of the content and of the script (spec 0028). */
  quality_report?: QualityReport | null;
  script_quality_report?: QualityReport | null;
}

export type TestCaseChange = Partial<Pick<TestCase, 'title' | 'steps' | 'expected_result' | 'evaluation_status' | 'confidence' | 'record_video'>> & {
  /** What the reviewer wants changed; teaches later generations (spec 0028). */
  feedback?: string;
};

const inProject = (projectId: string) => `/api/v1/projects/${encodeURIComponent(projectId)}`;
const at = (projectId: string) => `${inProject(projectId)}/testcases`;
const one = (projectId: string, testCaseId: string) => `${at(projectId)}/${encodeURIComponent(testCaseId)}`;
const ofRequirement = (projectId: string, requirementId: string) =>
  `${inProject(projectId)}/requirements/${encodeURIComponent(requirementId)}`;
const activity = (activityId: string) => ({ 'X-Activity-Id': activityId });

export const listTestCases = (projectId: string) => api<TestCase[]>(at(projectId));

/** A test case's stored golden score (spec 0023, AC-21). The fields are null unless `status` is `scored`. */
export interface GoldenMatch {
  /** `na` when the project has no golden cases, `not_scored` when this test case has no score yet. */
  status: 'na' | 'not_scored' | 'scored';
  match_found: boolean;
  similarity_percentage: number | null;
  verdict: 'match' | 'partial' | 'no_match' | null;
  reason: string | null;
  golden_test_case: { id: string; ref_id: string; title: string } | null;
  /** The test case or the golden set changed since it was scored. */
  stale: boolean;
  scored_at: string | null;
}

/** Keyed by test case ID. Reads stored scores only, never the LLM. */
export const getGoldenComparison = (projectId: string) =>
  api<Record<string, GoldenMatch>>(`${at(projectId)}/golden-dataset-comparison`);

/** Writes and scores test cases for the approved scenarios that have no approved test case. May take 20 minutes. */
export const generateTestCases = (projectId: string, requirementId: string, activityId: string) =>
  api<TestCase[]>(`${ofRequirement(projectId, requirementId)}/generate-testcases`, { method: 'POST', headers: activity(activityId) });

export const updateTestCase = (projectId: string, testCaseId: string, change: TestCaseChange) =>
  api<TestCase>(one(projectId, testCaseId), { method: 'PUT', json: change });

export const deleteTestCase = (projectId: string, testCaseId: string) => api(one(projectId, testCaseId), { method: 'DELETE' });

const notesOf = (testCaseId: string) => `/api/v1/testcases/${encodeURIComponent(testCaseId)}/notes`;
export const listTestCaseNotes = (testCaseId: string) => api<string[]>(notesOf(testCaseId));
export const addTestCaseNote = (testCaseId: string, note: string) => api(notesOf(testCaseId), { method: 'POST', json: { note } });

/** 20 data sets for one test case, saved on it. */
export const generateTestDataForTestCase = (projectId: string, requirementId: string, testCaseId: string, activityId: string) =>
  api<TestDataResult>(
    `${ofRequirement(projectId, requirementId)}/testcases/${encodeURIComponent(testCaseId)}/generate-testdata`,
    { method: 'POST', headers: activity(activityId) },
  );

interface ScriptJob {
  job_id: string;
  status: 'running' | 'completed' | 'failed';
  error: string | null;
  error_status: number | null;
  test_case: TestCase | null;
}

const JOB_POLL_MS = 3000;
const JOB_MAX_WAIT_MS = 60 * 60 * 1000;
const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Generation runs the steps live with many LLM calls, so FastAPI runs it as a job.
 * This asks every 3 seconds until it ends, and rides out a few failed asks.
 */
/** `language` is the Selenium language; FastAPI uses it only when the project lets each test case choose (spec 0029). */
export async function generateScript(
  projectId: string, testCaseId: string, framework: string, activityId: string, language?: string,
): Promise<TestCase> {
  let job = await api<ScriptJob>(`${one(projectId, testCaseId)}/generate-script/jobs`, {
    method: 'POST', json: language ? { framework, language } : { framework }, headers: activity(activityId),
  });
  const deadline = Date.now() + JOB_MAX_WAIT_MS;
  let failures = 0;
  while (job.status === 'running') {
    if (Date.now() > deadline) {
      throw new ApiError(0, 'The script is still being written after 60 minutes. It is saved to the test case when it finishes.');
    }
    await wait(JOB_POLL_MS);
    try {
      job = await api<ScriptJob>(`${inProject(projectId)}/script-generation-jobs/${encodeURIComponent(job.job_id)}`);
      failures = 0;
    } catch (error) {
      // A lost job (FastAPI restarted) or a lost login does not come back.
      if (error instanceof ApiError && [401, 403, 404].includes(error.status)) throw error;
      if (++failures >= 5) throw error;
    }
  }
  if (job.status === 'failed' || !job.test_case) throw new ApiError(job.error_status ?? 0, job.error || 'Script generation failed.');
  return job.test_case;
}

/** Inspects the site and checks the scripts of these test cases, in the background. */
export const validateScripts = (projectId: string, testCaseIds: string[], activityId: string) =>
  api(`${at(projectId)}/validate-scripts`, {
    method: 'POST', json: { test_case_ids: testCaseIds, confirmed_safe_test_run: true }, headers: activity(activityId),
  });

export const decideScriptHeal = (projectId: string, healId: string, decision: HealDecision) =>
  api<ScriptHeal>(`${at(projectId)}/script-heals/${encodeURIComponent(healId)}/${decision}`, { method: 'POST' });

/** Runs the stored script on the backend, with failure analysis and self healing. */
export const runWithHealing = (projectId: string, testCaseId: string) =>
  api<{ execution_id: string }>(`${one(projectId, testCaseId)}/execute`, { method: 'POST' });

/** A backend batch, counted toward the cycle when one is given. */
export const runBackendBatch = (projectId: string, testCaseIds: string[], testCycleId: string | null) => {
  const query = testCycleId ? `?${new URLSearchParams({ test_cycle_id: testCycleId })}` : '';
  return api<{ batch_id: string }>(`${inProject(projectId)}/batches/execute${query}`, { method: 'POST', json: testCaseIds });
};
