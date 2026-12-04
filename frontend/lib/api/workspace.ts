import type { Execution } from '@/lib/playwright/execution-queue';
import { api } from './client';

export interface WorkspaceScenario {
  id: string;
  scenario_name: string;
  description: string;
}

export interface WorkspaceTestCase {
  playwright_script: string | null;
  is_frozen?: boolean;
  scenario?: WorkspaceScenario | null;
}

export interface BatchTestCase {
  id: string;
  title: string;
  playwright_script: string | null;
  is_frozen: boolean;
}

export interface TestCaseSummary {
  id: string;
  title: string;
}

export interface ProjectRuns {
  executions: Execution[];
  queue: string[];
  current: string | null;
  /** A run of another project is active. */
  busy: boolean;
  /** Which of the runs were started in the workspace. */
  workspaceIds: string[];
}

export interface RunRequest {
  script: string;
  projectId: string;
  requirementId?: string;
  scenarioIds?: string[];
  testCaseIds: string[];
  browser: string;
  testData?: string | null;
  testCycleId?: string;
  batchId?: string;
}

const query = (values: Record<string, string>) => new URLSearchParams(values).toString();

export const listTestCases = (projectId: string) =>
  api<TestCaseSummary[]>(`/api/v1/projects/${encodeURIComponent(projectId)}/testcases`);

export const getWorkspaceTestCase = (projectId: string, testCaseId: string) =>
  api<WorkspaceTestCase>(`/api/v1/playwright/workspace?${query({ project_id: projectId, test_case_id: testCaseId })}`);

export const getWorkspaceBatch = (projectId: string, testCaseIds: string) =>
  api<{ test_cases: BatchTestCase[] }>(
    `/api/v1/playwright/workspace?${query({ project_id: projectId, test_case_ids: testCaseIds })}`,
  );

export const saveScript = (projectId: string, testCaseId: string, script: string) =>
  api('/api/v1/playwright/script', {
    method: 'PUT',
    json: { project_id: projectId, test_case_id: testCaseId, script },
  });

export const freezeScript = (testCaseId: string) =>
  api('/api/v1/playwright/freeze', { method: 'PUT', json: { test_case_id: testCaseId, is_frozen: true } });

export const startRun = (run: RunRequest) =>
  api<{ executionId: string }>('/api/execute', { method: 'POST', json: run });

export const getRun = (executionId: string) => api<Execution>(`/api/status?${query({ id: executionId })}`);

export const listRuns = (projectId: string) => api<ProjectRuns>(`/api/status?${query({ projectId })}`);

export const controlRun = (executionId: string, action: string) =>
  api<Execution>(`/api/status?${query({ id: executionId, action })}`, { method: 'PUT' });

export const getRunScreenshots = (executionId: string) =>
  api<{ allScreenshots?: string[] }>(`/api/artifacts/${encodeURIComponent(executionId)}`);
