import { api } from './client';

// The two dashboards (spec 0014, task 10). FastAPI's `DashboardMetricsResponse`.

export type DashboardScope = 'project' | 'release' | 'cycle';

export interface RecentExecution {
  id: string;
  test_case_id: string;
  tcName: string;
  tcCustomId: string;
  status: string;
  duration_seconds: number;
  /** Already formatted by FastAPI, such as "09:35 AM", or "N/A". */
  executed_at: string;
}

export interface DashboardMetrics {
  totalReqs: number;
  totalScenarios: number;
  totalTestCases: number;
  totalExecutions: number;
  /** A whole percent as text, such as "85%". */
  passRatio: string;
  coveragePct: string;
  uiCount: number;
  apiCount: number;
  manualCount: number;
  /** Test cases by their latest run. */
  passedCount: number;
  failedCount: number;
  yetToExecuteCount: number;
  /** Scenarios by decision. */
  approvedCount: number;
  rejectedCount: number;
  pendingCount: number;
  /** The last seven days with runs, oldest first, such as "Dec 07". */
  trendLabels: string[];
  trendPassed: number[];
  trendFailed: number[];
  domainLabels: string[];
  domainCountsData: number[];
  priorityHighCount: number;
  priorityMediumCount: number;
  priorityLowCount: number;
  defectOpenCount: number;
  defectResolvedCount: number;
  defectRetestCount: number;
  defectClosedCount: number;
  /** Up to five, newest first. */
  recentExecutions: RecentExecution[];
  isEmpty: boolean;
}

/** One project, narrowed to a release or a cycle. FastAPI ignores `id` for the project scope. */
export function getProjectMetrics(projectId: string, scope: DashboardScope, id: string | null) {
  const query = new URLSearchParams({ scope });
  if (scope !== 'project' && id) query.set('id', id);
  return api<DashboardMetrics>(`/api/v1/projects/${encodeURIComponent(projectId)}/dashboard-metrics?${query}`);
}

/** Every project the user may open. Superadmin and Admin only. */
export const getAllMetrics = () => api<DashboardMetrics>('/api/v1/dashboard/all-metrics');
