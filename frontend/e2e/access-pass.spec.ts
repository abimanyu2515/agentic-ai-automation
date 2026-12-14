import { type Page, type Route, expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

// Parity and access pass (spec 0014, task 13: AC-11, AC-21). Every page of the
// route map, at 1024 px, in all three themes: no sideways page scroll, axe at WCAG 2.2 AA
// (text contrast included), a keyboard walk where every stop shows its focus, and
// no uncaught error. Needs only the app. FastAPI and the workspace queue are made up.
const PROJECT = '66666666-6666-4666-8666-666666666666';
const REQ = 'req-1';
const SCENARIO = 'sc-1';
const CASE = 'tc-1';
const RUN = 'run-1';
const BATCH = 'batch-1';

const project = {
  id: PROJECT, name: 'Shop', description: 'The web shop', line_of_business: 'general', framework: 'playwright',
  created_at: '2026-12-01T10:00:00Z', target_url: 'https://shop.test', target_username: 'ada', is_safe_test_environment: false,
  golden_dataset: null, self_healing_enabled: true, a11y_enabled: true, a11y_gate_mode: 'warn', a11y_block_severity: 'serious',
  visual_enabled: false, visual_gate_mode: 'warn', visual_threshold_percent: 0.1, visual_mask_selectors: [],
};
const requirement = {
  id: REQ, project_id: PROJECT, requirement_ref_id: 'US01', title: 'Sign in', description: 'A shopper signs in with email and password.',
  status: 'approved', source: 'manual', release_id: null, created_at: '2026-12-02T10:00:00Z', updated_at: '2026-12-02T10:00:00Z',
};
const scenario = {
  id: SCENARIO, requirement_id: REQ, scenario_ref_id: 'US01-SC01', scenario_name: 'Sign in with a valid account',
  description: 'A known shopper signs in.', priority: 'high', path_type: 'happy_path', confidence: 0.9, approved: false, rejected: false,
  reviewer: null, approved_at: null, jira_sync_status: null, last_jira_sync_status: null, jira_issue_key: null, jira_issue_url: null,
};
const testCase = {
  id: CASE, scenario_id: SCENARIO, test_case_ref_id: 'US01-TC01', title: 'Sign in', preconditions: ['An account exists'],
  steps: ['Open the sign in page', 'Enter the email and password', 'Press Sign in'], expected_result: 'The account page opens',
  priority: 'high', status: 'not_run', confidence: 0.8, evaluation_status: 'pending', evaluation_reason: null, playwright_script: '',
  script_validation_status: 'unverified', script_validation_attempts: 0, script_validation_completed_at: null,
  script_validation_diagnostic: null, jira_issue_key: null, jira_issue_url: null, jira_sync_status: null, test_data_sets: [],
  latest_script_heal: null,
};
const run = (id: string, change: Record<string, unknown> = {}) => ({
  id, test_case_id: CASE, status: 'passed', duration_seconds: 3.5, error_message: null, screenshot_path: null, video_path: null,
  trace_path: null, executed_at: '2026-12-05T10:00:00Z', test_cycle_id: null, batch_id: null, failure_category: null,
  root_cause_summary: null, confidence: null, flaky_score: null, evidence: null, jira_bug_id: null, jira_bug_url: null,
  bug_report_id: null, heal_rerun_of: null, heal_ids: null, ...change,
});

const metrics = {
  totalReqs: 1, totalScenarios: 1, totalTestCases: 1, totalExecutions: 2, passRatio: '50%', coveragePct: '100%',
  uiCount: 1, apiCount: 0, manualCount: 0, passedCount: 1, failedCount: 1, yetToExecuteCount: 0,
  approvedCount: 0, rejectedCount: 0, pendingCount: 1, trendLabels: ['Dec 05'], trendPassed: [1], trendFailed: [1],
  domainLabels: ['general'], domainCountsData: [1], priorityHighCount: 1, priorityMediumCount: 0, priorityLowCount: 0,
  defectOpenCount: 0, defectResolvedCount: 0, defectRetestCount: 0, defectClosedCount: 0,
  recentExecutions: [{ id: RUN, test_case_id: CASE, tcName: 'Sign in', tcCustomId: 'US01-TC01', status: 'passed', duration_seconds: 3.5, executed_at: '10:00 AM' }],
  isEmpty: false,
};

/** Answers for the reads each page makes. Anything else is an empty list, so a page shows its empty state. */
function answer(path: string, search: URLSearchParams): unknown {
  const p = `/projects/${PROJECT}`;
  if (path === '/auth/me') {
    return { id: 'u1', email: 'ada@shop.test', full_name: 'Ada Admin', role: 'Superadmin', permissions: [] };
  }
  if (path === '/auth/authorize') return { project_id: PROJECT };
  if (path === '/projects') return [project];
  if (path === p) return project;
  if (path === '/dashboard/all-metrics' || path === `${p}/dashboard-metrics`) return metrics;
  if (path === `${p}/requirements`) return [requirement];
  if (path === `${p}/scenarios`) return [scenario];
  if (path === `${p}/testcases`) return [testCase];
  if (path === `${p}/testcases/golden-dataset-comparison`) return {};
  if (path === `${p}/executions`) return [run(RUN), run('run-2', { status: 'failed', batch_id: BATCH, executed_at: '2026-12-05T11:00:00Z' })];
  if (path === `${p}/executions/${RUN}`) return { execution: run(RUN), logs: [], timeline: [], artifacts: {}, report: {} };
  if (path === `${p}/traces`) return { provider: 'groq', model: 'llama', total_tokens: 100, estimated_cost_usd: 0.1, traces: [] };
  if (path === '/settings') {
    return {
      llm: { provider: 'groq', model: 'llama', temperature: 0.2, api_base: null }, llm_roles: {},
      workflow: { mode: 'langgraph', human_review_enabled: true, evaluation_threshold: 0.75 },
      browser: { type: 'chromium', headless: true },
      rag: { enabled: false, vector_db_provider: 'chroma', ragflow_api_base: '', ragflow_api_key_set: false },
      generation: { scenario_count: 3 }, evaluation: { duplicate_similarity_threshold: 0.75, relevance_rejection_threshold: 0.3 },
      jira: { base_url: '', email: '', api_token: '', project_key: '', default_issue_type: 'Story', verify_ssl: true, resolved_statuses: [] },
    };
  }
  if (path === '/token-usage/summary') {
    const totals = {
      calls: 0, prompt_tokens: 0, completion_tokens: 0, total_tokens: 0, cost_usd: 0, avg_tokens_per_call: 0, avg_cost_per_call: 0,
      avg_latency_ms: 0, errors: 0, error_rate: 0, retries: 0, unpriced_calls: 0,
    };
    return {
      ...totals, previous: totals, deltas: {}, unpriced_models: [],
      budget: { monthly_budget_usd: 0, alert_threshold_pct: 80, month_to_date_usd: 0, projected_month_end_usd: 0, used_pct: 0, projected_pct: 0, state: 'none' },
    };
  }
  if (path === '/token-usage/periods') return { tz: 'UTC', periods: [] };
  if (path === '/token-usage/timeseries') return { bucket: 'day', split_by: null, labels: [], series: [] };
  if (path === '/token-usage/breakdown') return { group_by: search.get('group_by'), rows: [] };
  if (path === '/token-usage/calls') return { page: 1, page_size: 25, total: 0, items: [] };
  if (path === '/token-usage/facets') return { agent: [], model: [], role: [], status: [] };
  if (path === '/token-usage/settings') return { monthly_budget_usd: 0, alert_threshold_pct: 80, pricing_overrides: {} };
  if (path === '/chat/config') return { enabled: true };
  if (path === `${p}/accessibility/reports` || path === `${p}/visual/reports`) return { items: [], total: 0, limit: 20, offset: 0 };
  if (path === `${p}/visual/baselines`) return { items: [] };
  return [];
}

async function fakeBackend(page: Page, signedIn = true) {
  if (signedIn) await page.context().addCookies([{ name: 'agentic_access', value: 'made-up', url: 'http://localhost' }]);
  await page.route('**/api/backend-status', (route) => route.fulfill({ json: { reachable: true } }));
  // The workspace queue knows one finished run of its own.
  const workspaceRun = {
    metadata: { executionId: RUN, projectId: PROJECT, status: 'passed', started: '2026-12-05T10:00:00Z', browser: 'chromium', testCaseIds: [CASE] },
    script: "test('sign in', async () => {});", timeline: [], artifacts: { screenshots: [], logs: [], console: [] },
  };
  await page.route('**/api/status?*', (route) => route.fulfill({
    json: new URL(route.request().url()).searchParams.has('id')
      ? workspaceRun
      : { executions: [workspaceRun], queue: [], current: null, busy: false, workspaceIds: [RUN] },
  }));
  await page.route('**/api/artifacts/**', (route) => route.fulfill({ status: 404, json: { detail: 'Not found' } }));
  const empty = (route: Route) => route.fulfill({ contentType: 'text/event-stream', body: '' });
  await page.route('**/api/stream?*', empty);
  await page.route('**/api/v1/**', (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname.replace('/api/v1', '');
    if (path.endsWith('stream')) return empty(route);
    if (path.includes('/healing-runs/')) return route.fulfill({ status: 404, json: { detail: 'Healing run not found' } });
    if (path.endsWith('/html')) return route.fulfill({ contentType: 'text/html', body: '<h1>Report</h1>' });
    if (request.method() !== 'GET') return route.fulfill({ status: 404, json: { detail: 'Not in this test' } });
    return route.fulfill({ json: answer(path, url.searchParams) });
  });
}

const inProject = (view: string) => `/projects/${PROJECT}/${view}`;

// The route map of spec 0014, plus the two not found pages.
const PAGES: [name: string, address: string][] = [
  ['Projects', '/projects'],
  ['All projects dashboard', '/dashboard'],
  ['Token utilization', '/token-utilization'],
  ...['general', 'external-tools', 'project', 'rbac', 'users', 'audit', 'admin'].map(
    (tab): [string, string] => [`Settings ${tab}`, `/settings/${tab}`],
  ),
  ['Project dashboard', inProject('dashboard')],
  ['Requirements', inProject('requirements')],
  ['Scenarios', inProject(`scenarios?requirement=${REQ}`)],
  ['Scenario review', inProject('scenarios/review')],
  ['Test cases', inProject(`test-cases?requirement=${REQ}`)],
  ['Test case review', inProject('test-cases/review')],
  ['Test data', inProject('test-data')],
  ['Object repository', inProject('object-repository')],
  ['Documents', inProject('documents')],
  ['Jira traceability', inProject('jira-traceability')],
  ['Workspace', inProject('workspace')],
  ['Workspace run', inProject(`workspace/runs/${RUN}`)],
  ['Executions', inProject('executions')],
  ['Backend run', inProject(`executions/${RUN}`)],
  ['Run report', inProject(`executions/${RUN}/report`)],
  ['Batch', inProject(`batches/${BATCH}`)],
  ['Batch report', inProject(`batches/${BATCH}/report`)],
  ['Bugs', inProject('bugs')],
  ['Reports', inProject('reports')],
  ['LangSmith', inProject('langsmith')],
  ['Unknown page', '/nothing-here'],
  ['Unknown project page', inProject('nothing-here')],
];

/** Tab through the page. Every stop must be on screen and show a focus ring. */
async function walkByKeyboard(page: Page, stops = 40) {
  const problems: string[] = [];
  // Rings fade in. Read them as they end up, not partway through.
  await page.addStyleTag({ content: '*, *::before, *::after { transition: none !important; animation: none !important; }' });
  const seen = new Set<string>();
  let previous = '';
  for (let i = 0; i < stops; i += 1) {
    await page.keyboard.press('Tab');
    const stop = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null;
      // Leaving the page, or reaching the dev tools button of `next dev`, ends the walk.
      if (!el || el === document.body || el.closest('nextjs-portal') || el.tagName === 'NEXTJS-PORTAL') return null;
      const box = el.getBoundingClientRect();
      const hasRing = (node: Element) => {
        const look = getComputedStyle(node);
        // Tailwind leaves shadows of all zeros on many elements. Only a shadow with a size draws a ring.
        const shadowSize = look.boxShadow.replace(/[a-z]+\([^)]*\)/g, '').match(/[1-9]/);
        return (look.outlineStyle !== 'none' && parseFloat(look.outlineWidth) > 0) || Boolean(shadowSize);
      };
      // The ring may sit on the element, or on a near parent that draws it with `focus-within` (a card
      // that is one link, or a code editor that takes the keys through a hidden input).
      const shown = (node: Element) => {
        const box = node.getBoundingClientRect();
        return box.width > 0 && box.height > 0 && getComputedStyle(node).visibility !== 'hidden';
      };
      let ring = false;
      let isShown = shown(el);
      for (let node: Element | null = el, depth = 0; node && depth < 8; node = node.parentElement, depth += 1) {
        if (hasRing(node) && shown(node)) {
          ring = true;
          isShown = true;
          break;
        }
      }
      const label = `${el.tagName.toLowerCase()} "${(el.getAttribute('aria-label') || el.textContent || '').trim().slice(0, 40)}"`;
      return { label, ring, shown: isShown, key: `${label}@${box.x},${box.y}` };
    });
    if (!stop) break; // focus left the page, the walk is complete
    if (stop.key === previous) {
      problems.push(`${stop.label} keeps the focus when Tab is pressed (a keyboard trap)`);
      break;
    }
    previous = stop.key;
    if (!stop.shown) problems.push(`${stop.label} has focus but cannot be seen`);
    else if (!stop.ring) problems.push(`${stop.label} shows no focus ring`);
    if (seen.has(stop.key)) break; // back at the start
    seen.add(stop.key);
  }
  return problems;
}

test('the script editor lets Tab move on, and Ctrl+M switches Tab to typing (AC-21)', async ({ page }) => {
  await fakeBackend(page);
  await page.goto(inProject('workspace'));
  const editor = page.locator('.monaco-editor').first();
  await expect(editor).toBeVisible();
  const inEditor = () => page.evaluate(() => Boolean(document.activeElement?.closest('.monaco-editor')));

  await editor.click();
  await page.keyboard.press('Tab');
  expect(await inEditor(), 'Tab leaves the editor').toBe(false);

  await editor.click();
  await page.keyboard.press('Control+M');
  await page.keyboard.press('Tab');
  expect(await inEditor(), 'after Ctrl+M, Tab types in the editor').toBe(true);

  await page.keyboard.press('Control+M');
  await page.keyboard.press('Tab');
  expect(await inEditor(), 'Ctrl+M again, and Tab leaves the editor').toBe(false);
});

for (const theme of ['dark', 'light', 'midnight'] as const) {
  test.describe(`${theme} theme at 1024 px`, () => {
    test.beforeEach(async ({ page }) => {
      await page.setViewportSize({ width: 1024, height: 800 });
      await page.addInitScript((value) => localStorage.setItem('theme', value), theme);
    });

    for (const [name, address] of PAGES) {
      test(`${name}: no sideways scroll, axe clean, every focus visible (AC-21)`, async ({ page }) => {
        const errors: string[] = [];
        page.on('pageerror', (error) => errors.push(error.message));
        await fakeBackend(page);
        await page.goto(address);
        await expect(page.locator('main h1').first()).toBeVisible();
        await page.waitForLoadState('networkidle');

        expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 'sideways page scroll').toBeLessThanOrEqual(0);

        // A report frame holds the generated report with its scripts off (AC-9), and axe waits
        // forever on a frame it cannot run in. So check the frame's title here, then set it aside.
        const untitledFrames = await page.evaluate(() => [...document.querySelectorAll('iframe[sandbox]')].filter((frame) => {
          const titled = Boolean(frame.getAttribute('title')?.trim());
          frame.remove();
          return !titled;
        }).length);
        expect(untitledFrames, 'report frames without a title').toBe(0);
        const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
        expect(violations.map(({ id, nodes }) => `${id}: ${nodes.map((n) => n.target.join(' ')).join(', ')}`)).toEqual([]);

        // The first stop is the skip link, and it moves the focus to the content.
        await page.locator('body').focus();
        await page.keyboard.press('Tab');
        await expect(page.getByRole('link', { name: 'Skip to the content' })).toBeFocused();
        await page.keyboard.press('Enter');
        await expect(page.locator('main#main')).toBeFocused();

        expect(await walkByKeyboard(page)).toEqual([]);
        expect(errors).toEqual([]);
      });
    }

    test('Login: axe clean, keyboard only sign in form (AC-21)', async ({ page }) => {
      await fakeBackend(page, false);
      await page.goto('/login');
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
      const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
      expect(violations.map(({ id, nodes }) => `${id}: ${nodes.map((n) => n.target.join(' ')).join(', ')}`)).toEqual([]);
      expect(await walkByKeyboard(page, 10)).toEqual([]);
    });
  });
}

