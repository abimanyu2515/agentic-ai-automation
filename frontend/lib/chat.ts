import type { ActionStatus, ChatAction, ActionTarget } from '@/lib/api/chat';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';

// The chat assistant's rules that need no React (spec 0005, spec 0014 *Chat view map*).

/** The kinds of item a message can be about, and their fixed labels (spec 0005, AC-27). */
export const ITEM_TYPE_LABELS: Record<string, string> = {
  requirement: 'requirement',
  scenario: 'scenario',
  test_case: 'test case',
  execution: 'execution',
  object_repository_page: 'page',
};

export interface ChatView {
  /** The old view name the server knows, or null when the page sends no context. */
  view: string | null;
  /** The text of the menu item for the page, for the context line. */
  label: string;
  /** An item the address itself names, such as the run of a run page. */
  routeItem: { type: string; id: string } | null;
}

const PROJECT_VIEWS: Record<string, [view: string | null, label: string]> = {
  dashboard: ['dashboard', 'QA Testing Dashboard'],
  requirements: ['requirements', 'Requirement'],
  scenarios: ['scenarios', 'Scenarios'],
  'scenarios/review': ['scenario-approval', 'Scenario review'],
  'test-cases': ['testcases', 'Test Cases'],
  'test-cases/review': ['testcase-approval', 'Test case review'],
  'test-data': ['testdatagent', 'Test Data'],
  'object-repository': ['object-repository', 'Object Repository'],
  // The server drops these two names, so nothing is sent (spec 0014).
  documents: [null, 'Knowledge Base'],
  bugs: [null, 'Bug Reports'],
  'jira-traceability': ['jira-traceability', 'Jira Traceability & Status'],
  workspace: ['playwright', 'Test Automation'],
  executions: ['executions', 'Execution Workspace'],
  reports: ['reports', 'Reports'],
  langsmith: ['langsmith', 'LangSmith'],
};

const GLOBAL_VIEWS: Record<string, [view: string, label: string]> = {
  dashboard: ['dashboard', 'QA Testing Dashboard'],
  projects: ['project', 'Project'],
  'token-utilization': ['token-utilization', 'Token Utilization'],
  settings: ['settings', 'Master Settings'],
};

const RUN_PAGE: [string, string] = ['execution-workspace', 'Execution Workspace'];

/** The view a page sends with a message, from its address. */
export function chatViewOf(pathname: string): ChatView {
  const parts = pathname.split('/').filter(Boolean).map(decodeURIComponent);
  const none: ChatView = { view: null, label: 'this page', routeItem: null };
  if (parts[0] !== 'projects' || parts.length < 3) {
    const found = GLOBAL_VIEWS[parts[0] ?? ''];
    return found ? { view: found[0], label: found[1], routeItem: null } : none;
  }
  const [page, id, extra] = parts.slice(2);
  const view = (pair: [string | null, string], routeItem: ChatView['routeItem'] = null): ChatView =>
    ({ view: pair[0], label: pair[1], routeItem });

  // Report pages of a run or a batch.
  if ((page === 'executions' || page === 'batches') && id && extra === 'report') return view(PROJECT_VIEWS.reports);
  if (page === 'executions' && id) return view(RUN_PAGE, { type: 'execution', id });
  if (page === 'batches' && id) return view(RUN_PAGE);
  if (page === 'workspace' && id === 'runs' && extra) return view(RUN_PAGE, { type: 'execution', id: extra });
  const pair = (id && PROJECT_VIEWS[`${page}/${id}`]) || PROJECT_VIEWS[page];
  return pair ? view(pair) : none;
}

const NAME_MAX = 60;

/** A name for the context line: whitespace collapsed, cut to 60 characters. */
export function shortName(name: string | null | undefined): string {
  const text = String(name ?? '').replace(/\s+/g, ' ').trim();
  return text.length > NAME_MAX ? `${text.slice(0, NAME_MAX)}…` : text;
}

/** The read only line above the input (AC-27). It is never sent to the server. */
export function contextLine(label: string, item: { type: string; name?: string | null } | null): string {
  if (!item) return `About: ${label}`;
  const type = ITEM_TYPE_LABELS[item.type] ?? item.type;
  const name = shortName(item.name);
  return name ? `About: ${type} '${name}'` : `About: ${type}`;
}

/** What the panel shows while a read tool runs ("Looking up test cases…"). */
export const TOOL_LABELS: Record<string, string> = {
  get_project_overview: 'the project overview',
  list_requirements: 'requirements',
  get_requirement: 'a requirement',
  list_scenarios: 'scenarios',
  list_test_cases: 'test cases',
  get_test_case: 'a test case',
  list_executions: 'executions',
  get_execution: 'an execution',
  get_dashboard_metrics: 'dashboard metrics',
  list_object_repository_pages: 'object repository pages',
  search_knowledge: 'the project knowledge base',
};

export const toolText = (tool: string) => `Looking up ${TOOL_LABELS[tool] ?? 'project data'}…`;

export const ACTION_STATUS_TEXT: Record<ActionStatus, string> = {
  proposed: 'Waiting for you',
  queued: 'Queued',
  running: 'Running…',
  succeeded: 'Done',
  failed: 'Failed',
  cancelled: 'Cancelled',
  expired: 'Expired, ask again',
};

export const isActive = (status: ActionStatus | undefined) => status === 'queued' || status === 'running';

/** The answers that mean something to the person typing (AC-17 to AC-19). */
export const SEND_ERROR_TEXT: Record<number, string> = {
  404: 'This conversation no longer exists. Start a new chat.',
  409: 'A reply is still being written in this conversation. Wait for it to finish.',
  429: 'Too many messages, wait a moment.',
};

const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`;

const FIELD_LABELS: Record<string, string> = {
  title: 'Title',
  description: 'Description',
  priority: 'Priority',
  business_domain: 'Business domain',
  scenario_name: 'Scenario name',
  steps: 'Steps',
  expected_result: 'Expected result',
  data: 'Test data',
};

export interface ActionDescription {
  title: string;
  listLabel: string;
  list: ActionTarget[];
}

/**
 * The main line and list of an action card. They come from the server's type,
 * parameters, and targets, never from the text the model wrote, so injected text
 * cannot relabel what will run (spec 0005, *Card rendering*).
 */
export function describeAction(action: ChatAction): ActionDescription {
  const targets = action.targets ?? [];
  const params = action.params ?? {};
  switch (action.type) {
    case 'generate_scenarios': {
      const requirement = targets.find(({ type }) => type === 'requirement');
      const replaced = targets.filter(({ type }) => type === 'scenario');
      const limit = Number(params.count);
      const title = `Generate ${limit ? `up to ${plural(limit, 'scenario')}` : 'scenarios'} for requirement '${requirement?.name ?? ''}'`;
      return params.mode === 'replace' && replaced.length
        ? { title, listLabel: `Then delete the ${plural(replaced.length, 'current scenario')} it replaces:`, list: replaced }
        : { title, listLabel: 'Keeps the existing scenarios.', list: [] };
    }
    case 'update_requirement':
    case 'update_scenario':
    case 'update_test_case': {
      const changes: Record<string, unknown> = params.changes ?? {};
      const oldValues: Record<string, unknown> = params.old_values ?? {};
      const text = (value: unknown) => (typeof value === 'string' ? value : value === undefined ? '' : JSON.stringify(value));
      return {
        title: `Update ${targets[0]?.name ?? action.type.replace('update_', '')}`,
        listLabel: 'Will set:',
        list: Object.entries(changes).map(([field, value]) => ({
          type: 'field',
          name: `${FIELD_LABELS[field] ?? field}: ${text(oldValues[field]) || '(empty)'} → ${text(value)}`,
        })),
      };
    }
    case 'review_test_case':
      return { title: params.decision === 'rejected' ? 'Reject test case' : 'Approve test case', listLabel: 'On:', list: targets };
    case 'review_scenario':
      return { title: params.decision === 'rejected' ? 'Reject scenario' : 'Approve scenario', listLabel: 'On:', list: targets };
    case 'report_bug':
      return { title: 'Draft a bug report (not sent to Jira)', listLabel: 'For:', list: targets };
    case 'submit_bug_report':
      return { title: 'Submit bug report to Jira', listLabel: 'Report:', list: targets };
    case 'generate_test_data':
      return { title: 'Generate test data (20 datasets)', listLabel: 'For:', list: targets };
    default: {
      const words = String(action.type || 'action').replace(/_/g, ' ');
      const label = action.danger === 'delete' ? 'Will delete:' : 'On:';
      return { title: words.charAt(0).toUpperCase() + words.slice(1), listLabel: targets.length ? label : '', list: targets };
    }
  }
}

const LINK_LABELS: Record<string, string> = {
  scenarios: 'Open scenarios',
  testcases: 'Open test cases',
  playwright: 'Open the workspace',
  executions: 'Open executions',
  bugs: 'Open bug report',
  requirements: 'Open requirements',
};

/**
 * Where a finished action card leads, from the server's `link_view` and `link_id`
 * (spec 0014, *Chat view map*). Null for a view the app does not link to.
 */
export function chatLink(
  projectId: string,
  linkView: string | null | undefined,
  linkId: string | null | undefined,
  requirementIds: readonly string[],
): { href: string; label: string } | null {
  const requirement = linkId && requirementIds.includes(linkId) ? linkId : undefined;
  const href = (() => {
    switch (linkView) {
      case 'requirements': return routes.requirements(projectId);
      case 'executions': return routes.executions(projectId);
      case 'playwright': return routes.workspace(projectId);
      case 'scenarios': return routes.scenarios(projectId, { requirement });
      case 'testcases': return routes.testCases(projectId, { requirement });
      case 'bugs': return routes.bugs(projectId, { report: linkId ?? undefined });
      default: return null;
    }
  })();
  return href && linkView ? { href, label: LINK_LABELS[linkView] } : null;
}

/** The data to load again when an action that changed these views succeeds (AC-16). */
export function affectedKeys(projectId: string, views: readonly string[]): unknown[][] {
  const found: unknown[][] = [];
  for (const view of new Set(views)) {
    if (view === 'scenarios') found.push(keys.scenarios(projectId));
    if (view === 'testcases' || view === 'playwright') found.push(keys.testCases(projectId), keys.goldenComparison(projectId));
    if (view === 'requirements') found.push(keys.requirements(projectId));
    if (view === 'executions' || view === 'reports') {
      found.push(keys.savedRuns(projectId), keys.liveRuns(projectId), keys.healingRuns(projectId), ['dashboard', projectId]);
    }
    if (view === 'bugs') found.push(['bug-reports', projectId]);
  }
  return found;
}

/**
 * The open rows of the list pages (spec 0005, *Open item rules*). A row is open
 * while it is expanded or being edited. The last entry is the most recent one.
 * Memory only, per tab.
 */
export class OpenRows {
  private readonly views = new Map<string, { id: string; expanded: boolean; editing: boolean }[]>();

  private rows(view: string) {
    let list = this.views.get(view);
    if (!list) this.views.set(view, (list = []));
    return list;
  }

  private bump(view: string, id: string) {
    const list = this.rows(view);
    const index = list.findIndex((row) => row.id === id);
    const row = index >= 0 ? list.splice(index, 1)[0] : { id, expanded: false, editing: false };
    list.push(row);
    return row;
  }

  private prune(view: string) {
    this.views.set(view, this.rows(view).filter((row) => row.expanded || row.editing));
  }

  /** Expanding a row makes it the most recent. Collapsing one still in edit keeps it open. */
  setExpanded(view: string, id: string, expanded: boolean) {
    if (expanded) {
      if (!this.rows(view).find((row) => row.id === id)?.expanded) this.bump(view, id).expanded = true;
      return;
    }
    const row = this.rows(view).find((entry) => entry.id === id);
    if (row) row.expanded = false;
    this.prune(view);
  }

  /** Entering edit makes the row the most recent. Cancel, save, and delete end it. */
  setEditing(view: string, id: string, editing: boolean) {
    if (editing) {
      this.bump(view, id).editing = true;
      return;
    }
    const row = this.rows(view).find((entry) => entry.id === id);
    if (row) row.editing = false;
    this.prune(view);
  }

  /** A row that left the screen: deleted, another requirement, another project. */
  remove(view: string, id: string) {
    this.views.set(view, this.rows(view).filter((row) => row.id !== id));
  }

  /** The most recently opened row still open, or null. */
  current(view: string): string | null {
    const list = this.rows(view);
    return list.length ? list[list.length - 1].id : null;
  }
}
