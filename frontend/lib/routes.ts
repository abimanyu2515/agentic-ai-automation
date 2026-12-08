// Every address of the app (spec 0014, *Route map*). Grows with each view.

type Query = Record<string, string | string[] | null | undefined>;

function withQuery(path: string, query: Query = {}): string {
  const params = new URLSearchParams();
  for (const [name, value] of Object.entries(query)) {
    const text = Array.isArray(value) ? value.join(',') : value;
    if (text) params.set(name, text);
  }
  const search = params.toString();
  return search ? `${path}?${search}` : path;
}

const inProject = (projectId: string, view: string) => `/projects/${encodeURIComponent(projectId)}/${view}`;

export const routes = {
  login: (next?: string) => withQuery('/login', { next }),
  allProjectsDashboard: () => '/dashboard',
  projects: () => '/projects',
  tokenUtilization: (query?: { project?: string }) => withQuery('/token-utilization', query),
  /** The project tab takes `?project=`. */
  settings: (tab = 'general', query?: { project?: string }) => withQuery(`/settings/${tab}`, query),
  dashboard: (projectId: string) => inProject(projectId, 'dashboard'),
  requirements: (projectId: string) => inProject(projectId, 'requirements'),
  scenarios: (projectId: string, query?: { requirement?: string }) => withQuery(inProject(projectId, 'scenarios'), query),
  scenarioReview: (projectId: string, query?: { requirement?: string }) => withQuery(inProject(projectId, 'scenarios/review'), query),
  testCases: (projectId: string, query?: { requirement?: string }) => withQuery(inProject(projectId, 'test-cases'), query),
  testCaseReview: (projectId: string, query?: { requirement?: string }) => withQuery(inProject(projectId, 'test-cases/review'), query),
  testData: (projectId: string, query?: { requirement?: string }) => withQuery(inProject(projectId, 'test-data'), query),
  objectRepository: (projectId: string) => inProject(projectId, 'object-repository'),
  documents: (projectId: string) => inProject(projectId, 'documents'),
  jiraTraceability: (projectId: string) => inProject(projectId, 'jira-traceability'),
  workspace: (projectId: string, query?: Query) => withQuery(inProject(projectId, 'workspace'), query),
  workspaceRun: (projectId: string, executionId: string) =>
    inProject(projectId, `workspace/runs/${encodeURIComponent(executionId)}`),
  executions: (projectId: string) => inProject(projectId, 'executions'),
  /** A backend run, live or finished. */
  execution: (projectId: string, executionId: string) => inProject(projectId, `executions/${encodeURIComponent(executionId)}`),
  /** A backend batch. The ID has no `BATCH-` in front. */
  batch: (projectId: string, batchId: string) => inProject(projectId, `batches/${encodeURIComponent(batchId)}`),
  /** The report of a run or a batch, in a frame with scripts off (AC-9). */
  executionReport: (projectId: string, executionId: string) => inProject(projectId, `executions/${encodeURIComponent(executionId)}/report`),
  batchReport: (projectId: string, batchId: string) => inProject(projectId, `batches/${encodeURIComponent(batchId)}/report`),
  bugs: (projectId: string, query?: { report?: string }) => withQuery(inProject(projectId, 'bugs'), query),
  reports: (projectId: string) => inProject(projectId, 'reports'),
  langsmith: (projectId: string) => inProject(projectId, 'langsmith'),
};

// The views of the old UI, `/#/<name>`, and where each one lives now.
const OLD_PROJECT_VIEWS: Record<string, string> = {
  dashboard: 'dashboard',
  requirements: 'requirements',
  scenarios: 'scenarios',
  'scenario-approval': 'scenarios/review',
  testcases: 'test-cases',
  'testcase-approval': 'test-cases/review',
  testdatagent: 'test-data',
  'object-repository': 'object-repository',
  documents: 'documents',
  'jira-traceability': 'jira-traceability',
  playwright: 'workspace',
  executions: 'executions',
  'execution-workspace': 'executions',
  bugs: 'bugs',
  reports: 'reports',
  langsmith: 'langsmith',
};
const OLD_GLOBAL_VIEWS: Record<string, string> = {
  project: routes.projects(),
  'project-start': routes.projects(),
  'token-utilization': routes.tokenUtilization(),
  settings: routes.settings(),
};

/** The new address of an old link such as `#/executions`, or null when it names no view. */
export function fromOldHash(hash: string, lastProjectId: string | null): string | null {
  const [view, id] = hash.replace(/^#\/?/, '').split('/');
  if (view === 'execution' && id) return `/execution/${encodeURIComponent(id)}`;
  if (Object.hasOwn(OLD_GLOBAL_VIEWS, view)) return OLD_GLOBAL_VIEWS[view];
  if (!Object.hasOwn(OLD_PROJECT_VIEWS, view)) return null;
  return lastProjectId ? inProject(lastProjectId, OLD_PROJECT_VIEWS[view]) : routes.projects();
}

/**
 * The old view behind a page that has not moved yet, or null for an unknown page.
 * `path` is the address, without the project. Goes away at the cutover.
 */
export function oldViewOf(path: string, isProjectPage: boolean): string | null {
  // Every page without a project has moved (task 11).
  const views = isProjectPage ? Object.entries(OLD_PROJECT_VIEWS) : [];
  const page = isProjectPage ? path : path.split('/')[0];
  return views.find(([, address]) => address === page)?.[0] ?? null;
}

/** Where to go after sign in: a path inside this app, else the start page. */
export function safeNext(next: string | null | undefined): string {
  const base = 'http://app.invalid';
  if (!next?.startsWith('/')) return '/';
  try {
    const url = new URL(next, base);
    const path = `${url.pathname}${url.search}${url.hash}`;
    // A path such as `/.//evil.example` becomes `//evil.example`, another website.
    return url.origin === base && !path.startsWith('//') ? path : '/';
  } catch {
    return '/';
  }
}
