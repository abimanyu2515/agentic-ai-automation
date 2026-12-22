import { describe, expect, test } from 'vitest';
import type { Project } from '../lib/api/projects';
import type { Settings } from '../lib/api/settings';
import type { BreakdownRow, PriceRow, Timeseries } from '../lib/api/token-usage';
import {
  NO_CLEANUP_YET, SETTINGS_TABS, auditProject, auditTone, canOpenTab, confirmsDelete, generalSchema, generalValues, matrixModules, permissionIdsOf, projectSettings,
  lastCleanup, projectSettingsSchema, projectSettingsValues, settingsUpdate, storageSummary,
} from '../lib/settings';
import {
  BUCKETS, DEFAULT_PREFS, NO_FILTERS, budgetProblem, colorOf, defaultBucket, deltaOf, formatCost, formatMs, formatTokens, labelFor, nextCallSort,
  nextSort, pageInfo, parsePrefs, prettyAgent, priceOverrides, rangeBounds, sortRows, timelineRows, usageQuery,
} from '../lib/token-usage';

// Token utilization, LangSmith, and Master Settings (spec 0014, task 11: AC-10, AC-11).

const role = (name: string, permissions: string[]) => ({ role: name, permissions });

describe('settings tabs', () => {
  const shown = (user: ReturnType<typeof role>) => SETTINGS_TABS.filter((tab) => canOpenTab(user, tab)).map(({ id }) => id);

  test('each seeded role sees the tabs whose routes it may read', () => {
    expect(shown(role('Superadmin', []))).toEqual(['general', 'external-tools', 'project', 'rbac', 'users', 'audit', 'admin']);
    // Admin: view only on Settings and Users, everything on Roles and Permissions.
    const admin = role('Admin', ['Settings.view', 'Users.view', 'Roles.view', 'Permissions.view', 'Permissions.edit']);
    // Admin opens Admin Controls for the storage card only (spec 0026, AC-19).
    expect(shown(admin)).toEqual(['general', 'external-tools', 'project', 'rbac', 'users', 'audit', 'admin']);
    expect(shown(role('Project Manager', ['Settings.view', 'TokenUsage.view']))).toEqual(['general', 'external-tools', 'project', 'audit']);
  });

  test('the grid needs both Roles.view and Permissions.view', () => {
    expect(shown(role('Custom', ['Settings.view', 'Roles.view']))).not.toContain('rbac');
  });
});

const settings: Settings = {
  llm: { provider: 'groq', model: 'llama', temperature: 0, api_base: null },
  llm_roles: null,
  workflow: { mode: 'langgraph', human_review_enabled: false, evaluation_threshold: 0.8 },
  browser: { type: 'firefox', headless: true },
  rag: { enabled: true, vector_db_provider: 'ragflow', ragflow_api_base: '', ragflow_api_key_set: true },
  evaluation: { duplicate_similarity_threshold: 0.7, relevance_rejection_threshold: 0.2 },
  jira: null,
};

describe('general settings', () => {
  test('the form starts from the settings, keeps 0 values, and never shows a key', () => {
    const values = generalValues(settings);
    expect(values.llmTemperature).toBe(0);
    expect(values.humanReview).toBe('false');
    expect(values.llmKey).toBe('');
    expect(values.ragKey).toBe('');
    expect(values.ragBase).toBe('http://localhost:9380');
    expect(values.jiraProjectKey).toBe('QA');
    expect(values.jiraVerifySsl).toBe('true');
  });

  test('saving sends the RAGFlow key only when one was typed, and splits the resolved statuses', () => {
    const values = generalValues(settings);
    expect(settingsUpdate(values).rag).not.toHaveProperty('ragflow_api_key');
    const update = settingsUpdate({ ...values, ragKey: 'new-key', jiraStatuses: ' Done, Closed ,, ', llmKey: '' });
    expect(update.rag.ragflow_api_key).toBe('new-key');
    expect(update.jira.resolved_statuses).toEqual(['Done', 'Closed']);
    expect(update.llm.api_key).toBeNull();
    expect(update.workflow.human_review_enabled).toBe(false);
    expect(update.jira.base_url).toBe('https://your-domain.atlassian.net');
  });

  test('numbers out of range are refused', () => {
    const values = generalValues(settings);
    expect(generalSchema.safeParse({ ...values, llmTemperature: 1.5 }).success).toBe(false);
    expect(generalSchema.safeParse(values).success).toBe(true);
  });
});

describe('access rights grid', () => {
  const permissions = [
    { id: 'p1', module: 'Dashboard', action: 'view' },
    { id: 'p2', module: 'Executions', action: 'view' },
    { id: 'p3', module: 'Knowledge', action: 'create' },
    { id: 'p4', module: 'Dashboard', action: 'edit' },
  ];

  test('rows are every module FastAPI lists, so saving never drops a permission the grid cannot show', () => {
    expect(matrixModules(permissions)).toEqual(['Dashboard', 'Executions', 'Knowledge']);
  });

  test('the ticks are the permissions of the chosen role only', () => {
    const matrix = { permissions, role_permissions: [{ role_id: 'r1', permission_id: 'p1' }, { role_id: 'r2', permission_id: 'p2' }] };
    expect([...permissionIdsOf(matrix, 'r1')]).toEqual(['p1']);
  });
});

describe('audit logs', () => {
  test('the action badge and the project name', () => {
    expect(auditTone('CREATE')).toBe('success');
    expect(auditTone('DELETE')).toBe('destructive');
    expect(auditTone('UPDATE')).toBe('warning');
    expect(auditTone('EXPORT')).toBe('secondary');
    expect(auditProject(null, [])).toBe('System');
    expect(auditProject('abcd1234-0000', [{ id: 'abcd1234-0000', name: 'Shop' }])).toBe('Shop');
    expect(auditProject('abcd1234-0000', [])).toBe('abcd1234…');
  });
});

const project = {
  id: 'p1', name: 'Shop', description: '', line_of_business: 'general', framework: 'playwright', created_at: '', target_url: 'https://shop.test',
  is_safe_test_environment: false, self_healing_enabled: true, target_username: 'ada',
} as Project;

describe('project settings', () => {
  test('deleting needs the name of the project, never an empty field', () => {
    expect(confirmsDelete(' shop ', 'Shop')).toBe(true);
    expect(confirmsDelete('Sho', 'Shop')).toBe(false);
    expect(confirmsDelete('', 'Shop')).toBe(false);
    expect(confirmsDelete(' ', ' ')).toBe(false);
  });

  test('defaults of the old view when the answer predates a field', () => {
    const values = projectSettingsValues({ ...project, self_healing_enabled: undefined as unknown as boolean });
    expect(values.selfHealing).toBe(true);
    expect(values.a11yEnabled).toBe(true);
    expect(values.visualEnabled).toBe(false);
    expect(values.bugConfidence).toBe(85);
    expect(values.visualThreshold).toBe(0.1);
    expect(values.password).toBe('');
  });

  test('an empty password keeps the stored one, and the confidence is sent from 0 to 1', () => {
    const sent = projectSettings({ ...projectSettingsValues(project), bugConfidence: 70, masks: ' .clock \n\n#ad\r\n' });
    expect(sent.target_password).toBe('');
    expect(sent.target_username).toBe('ada');
    expect(sent.bug_auto_submit_min_confidence).toBe(0.7);
    expect(sent.visual_mask_selectors).toEqual(['.clock', '#ad']);
  });

  test('reading pages with TinyFish is off unless the project says so, and is sent as chosen', () => {
    expect(projectSettingsValues(project).siteReader).toBe(false);
    const values = projectSettingsValues({ ...project, site_reader_enabled: true });
    expect(values.siteReader).toBe(true);
    expect(projectSettings(values).site_reader_enabled).toBe(true);
    expect(projectSettings({ ...values, siteReader: false }).site_reader_enabled).toBe(false);
  });

  test('the old checks: confidence and threshold from 0 to 100, at most 20 masks, an absolute address', () => {
    const values = projectSettingsValues(project);
    expect(projectSettingsSchema.safeParse({ ...values, bugConfidence: 101 }).success).toBe(false);
    expect(projectSettingsSchema.safeParse({ ...values, visualThreshold: -1 }).success).toBe(false);
    expect(projectSettingsSchema.safeParse({ ...values, masks: Array.from({ length: 21 }, (_, i) => `.m${i}`).join('\n') }).success).toBe(false);
    expect(projectSettingsSchema.safeParse({ ...values, targetUrl: 'shop.test' }).success).toBe(false);
    expect(projectSettingsSchema.safeParse(values).success).toBe(true);
  });
});

describe('token utilization preferences', () => {
  test('a broken or old hint falls back, value by value', () => {
    expect(parsePrefs(null)).toEqual(DEFAULT_PREFS);
    expect(parsePrefs('not json')).toEqual(DEFAULT_PREFS);
    const prefs = parsePrefs(JSON.stringify({ range: 'decade', split: '', groupBy: 'project_id', bucket: 'year', customFrom: '2026-01-01', autoRefresh: 'yes' }));
    expect(prefs).toMatchObject({ range: '30d', split: '', groupBy: 'project_id', bucket: '', customFrom: '2026-01-01', autoRefresh: false });
  });

  test('a remembered "Today" opens on the default range, so earlier days are never hidden', () => {
    expect(parsePrefs(JSON.stringify({ range: 'today' })).range).toBe('30d');
    expect(parsePrefs(JSON.stringify({ range: '90d' })).range).toBe('90d');
  });

  test('the interval can be monthly, and there is no automatic one to choose', () => {
    expect(BUCKETS.map(([, text]) => text)).toEqual(['Hourly', 'Daily', 'Weekly', 'Monthly']);
    expect(parsePrefs(JSON.stringify({ bucket: 'month' })).bucket).toBe('month');
  });
});

describe('date ranges', () => {
  const now = new Date(2026, 11, 8, 15, 30);

  test('each range starts where the old view started it, in local time', () => {
    expect(rangeBounds('today', '', '', now).from).toEqual(new Date(2026, 11, 8));
    expect(rangeBounds('mtd', '', '', now).from).toEqual(new Date(2026, 11, 1));
    expect(rangeBounds('7d', '', '', now).from).toEqual(new Date(now.getTime() - 7 * 864e5));
    expect(rangeBounds('all', '', '', now)).toEqual({ from: null, to: null });
  });

  test('a custom range includes its last day', () => {
    const { from, to } = rangeBounds('custom', '2026-12-01', '2026-12-03', now);
    expect(from).toEqual(new Date(2026, 11, 1));
    expect(to).toEqual(new Date(2026, 11, 4));
  });

  test('the interval follows the range unless chosen', () => {
    expect(defaultBucket('today')).toBe('hour');
    expect(defaultBucket('30d')).toBe('day');
    expect(defaultBucket('all')).toBe('month');
  });

  test('the query holds the bounds and only the filters that are set', () => {
    const query = usageQuery({ ...DEFAULT_PREFS, range: 'today' }, { ...NO_FILTERS, agent: 'scenario_agent', project_id: 'p1' }, now);
    expect(query).toEqual({ from: new Date(2026, 11, 8).toISOString(), agent: 'scenario_agent', project_id: 'p1' });
  });
});

describe('formats', () => {
  test('tokens, cost, and latency', () => {
    expect(formatTokens(9999)).toBe('9,999');
    expect(formatTokens(12345)).toBe('12.3K');
    expect(formatCost(0)).toBe('$0.00');
    expect(formatCost(0.0042)).toBe('$0.0042');
    expect(formatCost(12.5)).toBe('$12.50');
    expect(formatCost(25000)).toBe('$25K');
    expect(formatMs(850)).toBe('850 ms');
    expect(formatMs(1250)).toBe('1.3 s');
  });

  test('names of agents and projects', () => {
    expect(prettyAgent('test_case_agent')).toBe('Test Case Agent');
    expect(prettyAgent('')).toBe('Unattributed');
    expect(labelFor('project_id', 'p1', [{ id: 'p1', name: 'Shop' }])).toBe('Shop');
    expect(labelFor('project_id', '(none)', [])).toBe('No project');
    expect(labelFor('role', '(none)', [])).toBe('None');
  });
});

describe('interval names', () => {
  const names = (bucket: Timeseries['bucket'], moments: Date[]) =>
    timelineRows({ bucket, split_by: null, labels: moments.map((m) => m.toISOString()), series: [] }, 'cost', {}, []).rows.map((row) => row.label);

  test('months carry their year, and hours their day once there is more than one', () => {
    expect(names('month', [new Date(2026, 11, 1), new Date(2027, 0, 1)])).toEqual(['Dec 2026', 'Jan 2027']);
    expect(names('day', [new Date(2026, 11, 13)])).toEqual(['Dec 13']);
    expect(names('hour', [new Date(2026, 11, 13, 9)])).toEqual(['09:00 AM']);
    expect(names('hour', [new Date(2026, 11, 13, 9), new Date(2026, 11, 14, 9)])).toEqual(['Dec 13, 09:00 AM', 'Dec 14, 09:00 AM']);
  });
});

describe('chart colors', () => {
  const facets = { model: ['a', 'b', 'c', 'd', 'e', 'f'] };

  test('a value keeps its slot whatever the chart shows, and the sixth one is muted', () => {
    expect(colorOf('model', 'b', facets)).toBe('var(--chart-2)');
    expect(colorOf('model', 'f', facets)).toBe('var(--muted-foreground)');
    expect(colorOf('model', 'Other', facets)).toBe('var(--muted-foreground)');
    expect(colorOf(null, 'all', facets)).toBe('var(--chart-1)');
  });

  test('series get safe keys, so a model name with a dot is not read as a path', () => {
    const data: Timeseries = {
      bucket: 'day', split_by: 'model', labels: ['2026-12-01T00:00:00Z'],
      series: [{ key: 'gpt-4.1', tokens: [10], calls: [2], cost_usd: [0.5] }],
    };
    const cost = timelineRows(data, 'cost', { model: ['gpt-4.1'] }, []);
    expect(cost.series).toEqual([{ id: 's0', key: 'gpt-4.1', label: 'gpt-4.1', color: 'var(--chart-1)' }]);
    expect(cost.rows[0].s0).toBe(0.5);
    expect(timelineRows(data, 'calls', {}, []).rows[0].s0).toBe(2);
  });
});

describe('tables', () => {
  const row = (key: string, cost: number) => ({ key, cost_usd: cost }) as BreakdownRow;

  test('the breakdown sorts high to low first, then turns around', () => {
    const sort = nextSort({ key: 'cost_usd', dir: 'asc' }, 'calls');
    expect(sort).toEqual({ key: 'calls', dir: 'desc' });
    expect(nextSort({ key: 'calls', dir: 'desc' }, 'calls').dir).toBe('asc');
    expect(sortRows([row('a', 1), row('b', 3)], { key: 'cost_usd', dir: 'desc' }).map(({ key }) => key)).toEqual(['b', 'a']);
    expect(sortRows([row('b', 1), row('a', 3)], { key: 'key', dir: 'asc' }).map(({ key }) => key)).toEqual(['a', 'b']);
  });

  test('the call log sort and pages', () => {
    expect(nextCallSort('-created_at', 'created_at')).toBe('created_at');
    expect(nextCallSort('created_at', 'cost_usd')).toBe('-cost_usd');
    expect(pageInfo(2, 25, 60)).toEqual({ text: '26–50 of 60', pages: 3 });
    expect(pageInfo(1, 25, 0).pages).toBe(1);
  });
});

describe('deltas, budget, and prices', () => {
  test('up is bad for cost and good for calls', () => {
    expect(deltaOf(12, true)).toEqual({ text: '▲ 12% vs prior period', tone: 'bad' });
    expect(deltaOf(-5, true, false)).toEqual({ text: '▼ 5% vs prior period', tone: 'bad' });
    expect(deltaOf(null, true)?.text).toBe('no prior data');
    expect(deltaOf(10, false)).toBeNull();
  });

  test('a budget of 0 or more, an alert from 0 to 100', () => {
    expect(budgetProblem(0, 80)).toBeNull();
    expect(budgetProblem(-1, 80)).not.toBeNull();
    expect(budgetProblem(10, 101)).not.toBeNull();
    expect(budgetProblem(Number.NaN, 80)).not.toBeNull();
  });

  test('a changed price becomes custom, an untouched default stays a default, a custom one stays', () => {
    const rows = [
      { model: 'a', input_per_1m: 1, output_per_1m: 2 }, { model: 'b', input_per_1m: 3, output_per_1m: 4 },
      { model: 'c', input_per_1m: 5, output_per_1m: 6 },
    ] as PriceRow[];
    const custom = { c: { input_per_1m: 5, output_per_1m: 6 } };
    const typed = { a: { input_per_1m: 1, output_per_1m: 2 }, b: { input_per_1m: 9, output_per_1m: 4 }, c: { input_per_1m: 5, output_per_1m: 7 } };
    expect(priceOverrides(custom, rows, typed)).toEqual({ b: { input_per_1m: 9, output_per_1m: 4 }, c: { input_per_1m: 5, output_per_1m: 7 } });
    expect(priceOverrides({}, rows, { a: { input_per_1m: -1, output_per_1m: 2 } })).toBeNull();
    expect(priceOverrides({}, rows, { a: { input_per_1m: Number.NaN, output_per_1m: 2 } })).toBeNull();
  });
});

// Spec 0026, AC-19: the storage card.
describe('storage card', () => {
  const MB = 1024 * 1024;

  test('space used against the quota, with the tone of the cleanup limits', () => {
    expect(storageSummary({ used_bytes: 0, quota_bytes: 1024 * MB })).toEqual({ used: '0 B of 1 GB', percent: 0, label: '0%', tone: 'ok' });
    expect(storageSummary({ used_bytes: 850 * MB, quota_bytes: 1000 * MB }).tone).toBe('warn');
    const over = storageSummary({ used_bytes: 1100 * MB, quota_bytes: 1000 * MB });
    expect([over.percent, over.label, over.tone]).toEqual([100, '110%', 'full']);
    expect(storageSummary({ used_bytes: 5, quota_bytes: 0 }).percent).toBe(0);
  });

  test('the last cleanup, or the note that none ran since the restart', () => {
    expect(lastCleanup({ last_cleanup_at: null, last_cleanup_error: null })).toBe(NO_CLEANUP_YET);
    expect(lastCleanup({ last_cleanup_at: '2026-12-21T10:00:00Z', last_cleanup_error: 'Failed: expire' })).toMatch(/\. Failed: expire$/);
  });

  test('the tone changes only above 80 and above 90 percent, matching the cleanup limits (AC-15)', () => {
    const at = (percent: number) => storageSummary({ used_bytes: percent * MB, quota_bytes: 100 * MB }).tone;
    expect([at(80), at(81), at(90), at(91)]).toEqual(['ok', 'warn', 'warn', 'full']);
  });

  test('the label rounds, while the bar keeps the exact share', () => {
    const summary = storageSummary({ used_bytes: 2 * MB, quota_bytes: 3 * MB });
    expect(summary.label).toBe('67%');
    expect(summary.percent).toBeCloseTo(66.67, 1);
    expect(summary.used).toBe('2 MB of 3 MB');
  });

  test('a successful cleanup shows only its time, and an unreadable time is shown as sent', () => {
    expect(lastCleanup({ last_cleanup_at: '2026-12-21T10:00:00Z', last_cleanup_error: null })).toBe(new Date('2026-12-21T10:00:00Z').toLocaleString());
    expect(lastCleanup({ last_cleanup_at: 'soon', last_cleanup_error: null })).toBe('soon');
  });

  test('Superadmin, and anyone with Settings.edit, open the tab too', () => {
    const tab = SETTINGS_TABS.find(({ id }) => id === 'admin')!;
    expect(canOpenTab(role('Superadmin', []), tab)).toBe(true);
    expect(canOpenTab(role('Project Manager', ['Settings.edit']), tab)).toBe(true);
  });

  test('only Admin and Superadmin open the tab without Settings.edit', () => {
    const tab = SETTINGS_TABS.find(({ id }) => id === 'admin')!;
    expect(canOpenTab(role('Tester', ['Settings.view']), tab)).toBe(false);
    expect(canOpenTab(role('Project Manager', ['Settings.view']), tab)).toBe(false);
    expect(canOpenTab(role('Admin', []), tab)).toBe(true);
  });
});

describe('quality refinement settings (spec 0027)', () => {
  test('a server without refinement settings fills the form with the defaults', () => {
    const values = generalValues(settings);
    expect(values.refineEnabled).toBe('true');
    expect(values.refineTarget).toBe(95);
    expect(values.refineIterations).toBe(3);
  });

  test('saving always sends the whole refinement section', () => {
    const values = generalValues(settings);
    const update = settingsUpdate({ ...values, refineEnabled: 'false', refineScripts: 'false', refineIterations: 0 });
    expect(update.refinement.enabled).toBe(false);
    expect(update.refinement.max_iterations).toBe(0);
    expect(update.refinement.artifacts).toEqual({ scenarios: true, test_cases: true, bug_reports: true, scripts: false });
  });

  test('a target above 100 or a fractional retry limit is refused', () => {
    const values = generalValues(settings);
    expect(generalSchema.safeParse({ ...values, refineTarget: 120 }).success).toBe(false);
    expect(generalSchema.safeParse({ ...values, refineIterations: 1.5 }).success).toBe(false);
  });
});
