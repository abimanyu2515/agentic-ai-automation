import { MutationCache, QueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { ApiError } from '@/lib/api/client';

// Keys start with the area, then the project.
export const keys = {
  me: ['me'],
  projects: ['projects'],
  project: (projectId: string) => ['project', projectId],
  access: (projectId: string, need: string | null) => ['access', projectId, need],
  releases: (projectId: string) => ['releases', projectId],
  cycles: (projectId: string, releaseId: string | null) => ['cycles', projectId, releaseId],
  requirements: (projectId: string) => ['requirements', projectId],
  scenarios: (projectId: string) => ['scenarios', projectId],
  scenarioNotes: (projectId: string, scenarioId: string) => ['scenario-notes', projectId, scenarioId],
  testCases: (projectId: string) => ['test-cases', projectId],
  testCaseNotes: (projectId: string, testCaseId: string) => ['test-case-notes', projectId, testCaseId],
  goldenComparison: (projectId: string) => ['golden-comparison', projectId],
  goldenCases: (projectId: string) => ['golden-cases', projectId],
  /** Under `goldenCases`, so refreshing the summary refreshes every page too. */
  goldenCaseList: (projectId: string, offset: number, gapsOnly: boolean) => ['golden-cases', projectId, 'list', offset, gapsOnly],
  goldenRun: (projectId: string, runId: string) => ['golden-run', projectId, runId],
  savedRuns: (projectId: string) => ['saved-runs', projectId],
  /** Under `savedRuns`, so refreshing the saved runs refreshes this too. */
  batchRuns: (projectId: string, batchId: string) => ['saved-runs', projectId, 'batch', batchId],
  liveRuns: (projectId: string) => ['live-runs', projectId],
  runDetail: (projectId: string, executionId: string) => ['run-detail', projectId, executionId],
  runFiles: (projectId: string, executionId: string) => ['run-files', projectId, executionId],
  healingRuns: (projectId: string) => ['healing-runs', projectId],
  healingRun: (projectId: string, executionId: string) => ['healing-run', projectId, executionId],
  bugReports: (projectId: string, status: string) => ['bug-reports', projectId, status],
  bugReport: (projectId: string, reportId: string) => ['bug-report', projectId, reportId],
  documents: (projectId: string) => ['documents', projectId],
  objectPermissions: (projectId: string) => ['object-permissions', projectId],
  objectPages: (projectId: string) => ['object-pages', projectId],
  objectElements: (projectId: string, pageId: string) => ['object-elements', projectId, pageId],
  objectHeals: (projectId: string, status: string) => ['object-heals', projectId, status],
  objectScan: (projectId: string, scanId: string) => ['object-scan', projectId, scanId],
  dashboard: (projectId: string, scope: string, id: string | null) => ['dashboard', projectId, scope, id],
  allDashboard: ['dashboard', 'all'],
  /** The activity feed of one project, or `'all'` for every project the user may open. */
  activity: (projectId: string) => ['activity', projectId],
  scanReports: (projectId: string, kind: string) => ['scan-reports', projectId, kind],
  scanReport: (projectId: string, kind: string, reportId: string) => ['scan-report', projectId, kind, reportId],
  runScan: (projectId: string, kind: string, executionId: string) => ['run-scan', projectId, kind, executionId],
  baselines: (projectId: string) => ['baselines', projectId],
  traces: (projectId: string) => ['traces', projectId],
  // Global, not of one project.
  settings: ['settings'],
  externalTools: ['external-tools'],
  roles: ['roles'],
  permissionMatrix: ['permission-matrix'],
  users: ['users'],
  pendingUsers: ['users', 'pending'],
  auditLogs: ['audit-logs'],
  storageStatus: ['storage-status'],
  /** Every request of the Token utilization page starts with this. */
  tokenUsage: ['token-usage'],
  tokenUsageView: (view: string, ...params: unknown[]) => ['token-usage', view, ...params],
};

declare module '@tanstack/react-query' {
  interface Register {
    /** `ownsErrors`: the form shows its errors itself. A 403 is a toast anyway (AC-10). */
    mutationMeta: { ownsErrors?: boolean };
  }
}

export function createQueryClient() {
  return new QueryClient({
    defaultOptions: {
      // The client refreshes the login, and the backend banner asks again when
      // FastAPI is back, so a failed request is not repeated here. The servers are
      // on this machine, so they work without internet.
      queries: { retry: false, staleTime: 10_000, networkMode: 'always' },
      mutations: { retry: false, networkMode: 'always' },
    },
    mutationCache: new MutationCache({
      onError: (error, _variables, _result, mutation) => {
        const status = error instanceof ApiError ? error.status : null;
        if (status === 401) return; // the sign in dialog says it
        if (status === 403 || !mutation.meta?.ownsErrors) toast.error(error.message);
      },
    }),
  });
}
