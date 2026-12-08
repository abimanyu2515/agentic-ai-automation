import type { DashboardMetrics, DashboardScope } from '@/lib/api/dashboard';

// What the dashboards show, from FastAPI's numbers (spec 0014, task 10).
// The old dashboard also showed trend badges ("+2% change") and a health
// footer that always said "Connected". Neither had a source, so they are gone.

/** "85%" → 85. Anything else → 0. */
export function percentOf(text: string | null | undefined): number {
  const value = Number.parseInt(text ?? '', 10);
  return Number.isFinite(value) ? value : 0;
}

/** The fail rate as text, like the old card: 100 minus the pass rate, "0%" with no runs. */
export function failRatio(metrics: Pick<DashboardMetrics, 'totalExecutions' | 'passRatio'>): string {
  return metrics.totalExecutions > 0 ? `${100 - percentOf(metrics.passRatio)}%` : '0%';
}

export interface ScopeChoice {
  scope: DashboardScope;
  /** The release or cycle the scope narrows to. Null for the project. */
  id: string | null;
  label: string;
}

/** The release or cycle chosen in the top bar. Without one, the scope falls back to the whole project. */
export function scopeChoice(
  scope: DashboardScope,
  release: { id: string; name: string } | null,
  cycle: { id: string; name: string } | null,
): ScopeChoice {
  if (scope === 'release' && release) return { scope, id: release.id, label: `Release: ${release.name}` };
  if (scope === 'cycle' && cycle) return { scope, id: cycle.id, label: `Test cycle: ${cycle.name}` };
  if (scope === 'release') return { scope: 'project', id: null, label: 'No release chosen, showing the whole project' };
  if (scope === 'cycle') return { scope: 'project', id: null, label: 'No test cycle chosen, showing the whole project' };
  return { scope, id: null, label: 'The whole project' };
}

export type StepState = 'completed' | 'active' | 'pending';

export interface WorkflowInput {
  requirements: number;
  scenarios: number;
  hasApprovedScenario: boolean;
  testCases: number;
  hasScript: boolean;
  executions: number;
}

/** The seven steps of the workflow. A step is done only when every step before it is. */
export function workflowSteps(input: WorkflowInput): { label: string; state: StepState }[] {
  const done = [
    input.requirements > 0,
    input.scenarios > 0,
    input.hasApprovedScenario,
    input.testCases > 0,
    input.hasScript,
    input.executions > 0,
  ];
  const labels = [
    'Requirement analysis', 'Scenario drafting', 'Human scenario approval', 'Test case generation',
    'Playwright scripting', 'Automated execution',
  ];
  const steps: { label: string; state: StepState }[] = [];
  let isOpen = true;
  done.forEach((isDone, index) => {
    // The first step has nothing before it, so it is never "in progress".
    const state: StepState = !isOpen ? 'pending' : isDone ? 'completed' : index === 0 ? 'pending' : 'active';
    steps.push({ label: labels[index], state });
    if (state !== 'completed') isOpen = false;
  });
  steps.push({ label: 'Execution reporting', state: steps[steps.length - 1].state === 'completed' ? 'completed' : 'pending' });
  return steps;
}

export const STEP_LOOK: Record<StepState, { text: string; badge: 'success' | 'warning' | 'outline' }> = {
  completed: { text: 'Completed', badge: 'success' },
  active: { text: 'In progress', badge: 'warning' },
  pending: { text: 'Pending', badge: 'outline' },
};

/** The trend rows for the chart: one per day, oldest first. */
export function trendRows(metrics: Pick<DashboardMetrics, 'trendLabels' | 'trendPassed' | 'trendFailed'>) {
  return metrics.trendLabels.map((day, index) => ({
    day,
    passed: metrics.trendPassed[index] ?? 0,
    failed: metrics.trendFailed[index] ?? 0,
  }));
}

/** Requirements per business domain. */
export function domainRows(metrics: Pick<DashboardMetrics, 'domainLabels' | 'domainCountsData'>) {
  return metrics.domainLabels.map((domain, index) => ({ domain, count: metrics.domainCountsData[index] ?? 0 }));
}

/** "12.3 s", from FastAPI's seconds. */
export const formatSeconds = (seconds: number) => `${(Number(seconds) || 0).toFixed(1)} s`;
