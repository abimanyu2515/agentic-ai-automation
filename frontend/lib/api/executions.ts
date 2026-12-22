import type { ProvenanceMap } from '@/lib/ai-provenance';
import type { QualityReport } from '@/lib/quality';
import { api } from './client';

// Backend runs, batches, self healing runs, bug reports, and reports (spec 0014, task 8).
// Types are written by hand from the FastAPI models, so a new field needs a change here.

export type SavedStatus = 'passed' | 'failed' | 'skipped' | 'error';

/** `pending` until the background analysis lands. `done`, `fallback`, and `skipped` are final. */
export type AnalysisStatus = 'pending' | 'done' | 'fallback' | 'skipped';

/** A saved run, `ExecutionResult` in FastAPI. Workspace runs are saved here too, once they report back. */
export interface SavedRun {
  id: string;
  test_case_id: string;
  status: SavedStatus;
  duration_seconds: number;
  error_message: string | null;
  screenshot_path: string | null;
  video_path: string | null;
  trace_path: string | null;
  executed_at: string;
  test_cycle_id: string | null;
  batch_id: string | null;
  failure_category: string | null;
  root_cause_summary: string | null;
  trace_analysis: string | null;
  screenshot_findings: string | null;
  suggest_retry: boolean | null;
  retest_pending_candidate: boolean | null;
  failing_step: string | null;
  evidence: string[] | null;
  confidence: number | null;
  flaky_score: number | null;
  frontend_error_detected: boolean | null;
  frontend_error_details: string | null;
  run_history_summary: { runs?: number; flips?: number } | null;
  jira_bug_id: string | null;
  jira_bug_url: string | null;
  bug_report_id: string | null;
  heal_rerun_of: string | null;
  heal_ids: string[] | null;
  /** Where the failure analysis of a failed run stands (spec 0024). Null for passed runs and older runs. */
  analysis_status?: AnalysisStatus | null;
  analyzed_at?: string | null;
  /** `analysis`, the failure analysis (spec 0017). */
  ai_provenance?: ProvenanceMap;
}

export interface RunDetail {
  execution: SavedRun;
  logs: string[];
  /** Saved report paths, empty when none was built. */
  report: Record<string, unknown>;
}

/** A file the run captured (spec 0026). A file that is not listed was never captured. */
export interface RunFile {
  kind: string;
  file_name: string;
  state: 'available' | 'removed_age' | 'removed_space';
  /** Null for a removed file. */
  url: string | null;
  size_bytes: number;
  expires_at: string | null;
}

export interface RunFiles {
  items: RunFile[];
  retention_days: number;
}

export interface LocatorHeal {
  key?: string;
  new_main_locator?: string | null;
  status?: string;
  verified?: string | null;
}

export interface HealingRun {
  /** The execution ID of the run. */
  id: string;
  test_case_id: string;
  test_case_title: string;
  status: 'running' | string;
  stage: string;
  outcome: string | null;
  message: string;
  locator_heals: LocatorHeal[];
  script_heals: LocatorHeal[];
  test_status: SavedStatus | null;
  started_at: string;
  updated_at: string;
  finished_at: string | null;
}

export type BugStatus = 'draft' | 'submit_failed' | 'submitted' | 'linked_duplicate' | 'resolved' | 'dismissed';

export interface BugReport {
  id: string;
  execution_id: string | null;
  test_case_id: string | null;
  title: string;
  summary: string;
  steps_to_reproduce: string[];
  expected_result: string;
  actual_result: string;
  severity: string;
  priority: string;
  environment: Record<string, string>;
  failing_step: string | null;
  root_cause: string | null;
  evidence: string[];
  confidence: number | null;
  failure_category: string | null;
  a11y_rule_id: string | null;
  wcag_criteria: string[];
  occurrences: { execution_id: string | null; executed_at: string }[];
  status: BugStatus;
  jira_key: string | null;
  jira_url: string | null;
  duplicate_of_jira_key: string | null;
  submit_error: string | null;
  dismiss_reason: string | null;
  updated_at: string;
  /** `draft`. Missing when the draft was written from rules, without AI (spec 0017, AC-3). */
  ai_provenance?: ProvenanceMap;
  /** The quality check of the LLM draft before review (spec 0028). */
  quality_report?: QualityReport | null;
}

export type BugChange = Pick<BugReport, 'title' | 'summary' | 'steps_to_reproduce' | 'expected_result' | 'actual_result' | 'severity' | 'priority'>;

const inProject = (projectId: string) => `/api/v1/projects/${encodeURIComponent(projectId)}`;
const runAt = (projectId: string, executionId: string) => `${inProject(projectId)}/executions/${encodeURIComponent(executionId)}`;
const bugAt = (projectId: string, reportId: string) => `${inProject(projectId)}/bug-reports/${encodeURIComponent(reportId)}`;

export const listSavedRuns = (projectId: string) => api<SavedRun[]>(`${inProject(projectId)}/executions`);
/** Only the runs of one batch (spec 0024, AC-16). */
export const listBatchRuns = (projectId: string, batchId: string) =>
  api<SavedRun[]>(`${inProject(projectId)}/executions?batch_id=${encodeURIComponent(batchId)}`);
export const getRunDetail = (projectId: string, executionId: string) => api<RunDetail>(runAt(projectId, executionId));
export const listRunFiles = (projectId: string, executionId: string) => api<RunFiles>(`${runAt(projectId, executionId)}/files`);
export const deleteRun = (projectId: string, executionId: string) => api<{ detail: string }>(runAt(projectId, executionId), { method: 'DELETE' });
export const deleteFailedRuns = (projectId: string) =>
  api<{ detail: string }>(`${inProject(projectId)}/executions/failed`, { method: 'DELETE' });

export const listHealingRuns = (projectId: string) => api<HealingRun[]>(`${inProject(projectId)}/healing-runs`);
export const getHealingRun = (projectId: string, executionId: string) =>
  api<HealingRun>(`${inProject(projectId)}/healing-runs/${encodeURIComponent(executionId)}`);

export const listBugReports = (projectId: string, status: BugStatus | '') =>
  api<BugReport[]>(`${inProject(projectId)}/bug-reports${status ? `?${new URLSearchParams({ status })}` : ''}`);
export const getBugReport = (projectId: string, reportId: string) => api<BugReport>(bugAt(projectId, reportId));
/** Drafts a report for a failed run, or returns the one it already has. */
export const draftBugReport = (projectId: string, executionId: string) =>
  api<BugReport>(`${runAt(projectId, executionId)}/bug-report`, { method: 'POST' });
export const updateBugReport = (projectId: string, reportId: string, change: BugChange) =>
  api<BugReport>(bugAt(projectId, reportId), { method: 'PATCH', json: change });
export const submitBugReport = (projectId: string, reportId: string) =>
  api<BugReport>(`${bugAt(projectId, reportId)}/submit`, { method: 'POST' });
export const dismissBugReport = (projectId: string, reportId: string, reason: string) =>
  api<BugReport>(`${bugAt(projectId, reportId)}/dismiss`, { method: 'POST', json: { reason } });

// Addresses the browser opens itself: a frame, a download, or a stream.
export const files = {
  runHtml: (projectId: string, executionId: string) => `${runAt(projectId, executionId)}/html`,
  runPdf: (projectId: string, executionId: string) => `${runAt(projectId, executionId)}/pdf`,
  runJunit: (projectId: string, executionId: string) => `${runAt(projectId, executionId)}/junit`,
  runScreenshot: (projectId: string, executionId: string) => `${runAt(projectId, executionId)}/screenshot`,
  runVideo: (projectId: string, executionId: string) => `${runAt(projectId, executionId)}/video`,
  /** The engine's own report of a workspace run. */
  engineReport: (executionId: string) => `/api/artifacts/${encodeURIComponent(executionId)}/report`,
  batchHtml: (projectId: string, batchId: string) => `${inProject(projectId)}/batches/${encodeURIComponent(batchId)}/html`,
  /** Keyed by the test case, not the run. */
  runStream: (projectId: string, testCaseId: string) => `${inProject(projectId)}/testcases/${encodeURIComponent(testCaseId)}/execution-stream`,
  batchStream: (projectId: string, batchId: string) => `${inProject(projectId)}/batches/${encodeURIComponent(batchId)}/stream`,
};
