import type { Me } from '@/lib/api/auth';

// Who sees what (spec 0014, *Permission map*). This only tidies the app:
// FastAPI checks every request.

/** "Module.action", or a role that has no permission of its own. */
export type Need = `${string}.${string}` | 'Superadmin' | 'Admin';

export function can(user: Pick<Me, 'role' | 'permissions'>, need: Need | null): boolean {
  if (need === null || user.role === 'Superadmin') return true;
  if (need === 'Superadmin') return false;
  if (need === 'Admin') return user.role === 'Admin';
  return user.permissions.includes(need);
}

// The longest match counts, so `scenarios/review` has its own permission.
const PROJECT_PAGES: Record<string, Need> = {
  dashboard: 'Dashboard.view',
  requirements: 'Requirements.view',
  scenarios: 'Scenarios.view',
  'scenarios/review': 'Scenarios.edit',
  'test-cases': 'TestCases.view',
  'test-cases/review': 'TestCases.edit',
  'test-data': 'TestCases.view',
  'object-repository': 'ObjectRepository.view',
  documents: 'Knowledge.view',
  'jira-traceability': 'TestCases.view',
  workspace: 'Playwright.view',
  // A run opens from the Executions list, and its data needs this one.
  'workspace/runs': 'Executions.view',
  executions: 'Executions.view',
  batches: 'Executions.view',
  bugs: 'Executions.view',
  reports: 'Reports.view',
  langsmith: 'Superadmin',
};

const GLOBAL_PAGES: Record<string, Need> = {
  dashboard: 'Admin',
  'token-utilization': 'TokenUsage.view',
  settings: 'Settings.view',
};

/** What a page needs, from its address. Null for a page any signed in user may open. */
export function pageNeeds(pathname: string): Need | null {
  const [, first, , ...rest] = pathname.split('/');
  if (first !== 'projects') return GLOBAL_PAGES[first] ?? null;
  return PROJECT_PAGES[rest.slice(0, 2).join('/')] ?? PROJECT_PAGES[rest[0]] ?? null;
}
