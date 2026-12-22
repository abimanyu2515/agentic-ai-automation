import { type Page, type Route, expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

// Executions, run and batch pages, reports, and bugs (spec 0014, task 8: AC-9, AC-11, AC-14, AC-16).
// Needs only the app. FastAPI and the workspace queue are made up here, streams included.
const PROJECT = '33333333-3333-4333-8333-333333333333';
const EVERYTHING = ['Executions.view', 'Executions.create', 'Executions.edit', 'Executions.delete', 'Reports.view', 'TestCases.view'];

const saved = (id: string, change: Record<string, unknown> = {}) => ({
  id, test_case_id: 't1', status: 'passed', duration_seconds: 3.5, error_message: null, screenshot_path: null, video_path: null,
  trace_path: null, executed_at: '2026-12-05T10:00:00Z', test_cycle_id: null, batch_id: null, failure_category: null,
  root_cause_summary: null, trace_analysis: null, screenshot_findings: null, suggest_retry: null, retest_pending_candidate: null,
  failing_step: null, evidence: null, confidence: null, flaky_score: null, frontend_error_detected: null, frontend_error_details: null,
  run_history_summary: null, jira_bug_id: null, jira_bug_url: null, bug_report_id: null, heal_rerun_of: null, heal_ids: null, ...change,
});

const failedRun = saved('run-failed', {
  status: 'failed', test_case_id: 't2', executed_at: '2026-12-05T11:00:00Z', failure_category: 'Product Bug',
  root_cause_summary: 'The <b>cart</b> total is wrong', confidence: 0.91, flaky_score: 0.6, failing_step: 'Check the total',
  evidence: ['expected 10, got 12'], screenshot_path: 'shot.png', error_message: 'Assertion failed',
});
const batchRuns = [
  saved('b-run-1', { batch_id: 'batch-1', test_case_id: 't1', executed_at: '2026-12-05T09:00:00Z', test_cycle_id: 'c1' }),
  saved('b-run-2', { batch_id: 'batch-1', test_case_id: 't2', status: 'failed', executed_at: '2026-12-05T09:01:00Z', test_cycle_id: 'c1' }),
];

const bug = (change: Record<string, unknown> = {}) => ({
  id: 'bug-1', execution_id: 'run-failed', test_case_id: 't2', title: 'Cart total is wrong', summary: 'Total adds tax twice',
  steps_to_reproduce: ['Add an item', 'Open the cart'], expected_result: '10', actual_result: '12', severity: 'major', priority: 'high',
  environment: { browser: 'chromium' }, failing_step: 'Check the total', root_cause: 'Tax', evidence: ['expected 10'], confidence: 0.9,
  failure_category: 'Product Bug', a11y_rule_id: null, wcag_criteria: [], occurrences: [{ execution_id: 'run-failed', executed_at: '2026-12-05T11:00:00Z' }],
  status: 'draft', jira_key: null, jira_url: null, duplicate_of_jira_key: null, submit_error: null, dismiss_reason: null,
  updated_at: '2026-12-05T11:05:00Z', ...change,
});

const sse = (route: Route, events: object[]) =>
  route.fulfill({ contentType: 'text/event-stream', body: events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join('') });

interface Fake {
  permissions?: string[];
  healing?: object[];
  runStream?: object[];
  batchStream?: object[];
  /** The FastAPI report of a run answers 404, so the engine's own file is used. */
  noBackendReport?: boolean;
}

async function fakeBackend(page: Page, { permissions = EVERYTHING, healing = [], runStream = [], batchStream = [], noBackendReport = false }: Fake = {}) {
  let bugs = [bug()];
  const writes: { method: string; path: string; body: unknown }[] = [];

  await page.context().addCookies([{ name: 'better-auth.session_token', value: 'made-up', url: 'http://localhost' }]);
  await page.route('**/api/backend-status', (route) => route.fulfill({ json: { reachable: true } }));
  // The workspace queue knows one run of its own, still going.
  await page.route('**/api/status?*', (route) => route.fulfill({
    json: {
      executions: [{
        metadata: { executionId: 'ws-run', projectId: PROJECT, status: 'running', started: '2026-12-05T12:00:00Z', browser: 'chromium', testCaseIds: ['t1'] },
        script: '', timeline: [], artifacts: { screenshots: [], logs: [], console: [] },
      }],
      queue: [], current: 'ws-run', busy: false, workspaceIds: ['ws-run'],
    },
  }));
  await page.route('**/api/artifacts/*/report', (route) => route.fulfill({
    contentType: 'text/html',
    body: '<html><body><h1>Engine report</h1><script>document.body.dataset.ran = "yes"</script></body></html>',
  }));
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request();
    const method = request.method();
    const path = new URL(request.url()).pathname.replace('/api/v1', '');
    const body = method === 'GET' ? null : request.postDataJSON();
    if (method !== 'GET' && !path.startsWith('/auth')) writes.push({ method, path, body });

    if (path === '/auth/me') return route.fulfill({ json: { id: 'u1', email: 'a@b.c', full_name: 'Ada Tester', role: 'Tester', permissions } });
    if (path === '/auth/authorize') return route.fulfill({ json: { project_id: PROJECT } });
    const project = {
      id: PROJECT, name: 'Shop', description: '', line_of_business: 'general', framework: 'playwright', created_at: '2026-12-01T10:00:00Z',
      target_url: null, is_safe_test_environment: false, self_healing_enabled: true,
    };
    if (path === '/projects') return route.fulfill({ json: [project] });
    if (path === `/projects/${PROJECT}`) return route.fulfill({ json: project });
    if (path.endsWith('/releases')) return route.fulfill({ json: [] });
    if (path.endsWith('/testcases')) {
      return route.fulfill({ json: [{ id: 't1', test_case_ref_id: 'US01-TC01', title: 'Sign in' }, { id: 't2', test_case_ref_id: 'US02-TC01', title: 'Checkout' }] });
    }
    if (path.endsWith('/execution-stream')) return sse(route, runStream);
    if (path.endsWith('/batches/batch-1/stream')) return sse(route, batchStream);
    if (path.endsWith('/batches/batch-1/html')) return route.fulfill({ contentType: 'text/html', body: '<h1>Batch report</h1>' });
    if (path.endsWith('/batches/execute')) return route.fulfill({ json: { status: 'started', batch_id: 'batch-2' } });
    if (path.endsWith('/execute')) return route.fulfill({ json: { status: 'started', execution_id: 'run-new' } });
    if (path.endsWith('/healing-runs')) return route.fulfill({ json: healing });
    if (path.includes('/healing-runs/')) {
      const found = healing.find((run: any) => path.endsWith(run.id));
      return found ? route.fulfill({ json: found }) : route.fulfill({ status: 404, json: { detail: 'Healing run not found' } });
    }
    if (path.endsWith('/executions/run-failed/html')) {
      if (noBackendReport) return route.fulfill({ status: 404, json: { detail: 'HTML report not found' } });
      return route.fulfill({ contentType: 'text/html', body: '<html><body><h1>Backend report</h1><script>document.body.dataset.ran = "yes"</script></body></html>' });
    }
    if (path.endsWith('/executions/run-failed/screenshot')) return route.fulfill({ status: 404, json: { detail: 'Screenshot not found' } });
    if (path.endsWith('/executions/run-failed')) {
      return route.fulfill({ json: { execution: failedRun, logs: [], timeline: [], artifacts: {}, report: {} } });
    }
    if (path.endsWith('/executions/run-failed/bug-report')) return route.fulfill({ json: bugs[0] });
    if (path.endsWith('/executions/failed')) return route.fulfill({ json: { detail: 'Deleted 1 failed executions' } });
    if (path.endsWith('/executions')) return route.fulfill({ json: [saved('run-ok'), failedRun, ...batchRuns] });
    if (path.endsWith('/bug-reports/bug-1/submit')) {
      bugs = [bug({ status: 'submitted', jira_key: 'SHOP-7', jira_url: 'https://jira.example.test/SHOP-7' })];
      return route.fulfill({ json: bugs[0] });
    }
    if (path.endsWith('/bug-reports/bug-1/dismiss')) {
      bugs = [bug({ status: 'dismissed', dismiss_reason: (body as any).reason })];
      return route.fulfill({ json: bugs[0] });
    }
    if (path.endsWith('/bug-reports/bug-1')) {
      if (method === 'PATCH') bugs = [{ ...bugs[0], ...(body as object), updated_at: '2026-12-05T12:00:00Z' }];
      return route.fulfill({ json: bugs[0] });
    }
    if (path.endsWith('/bug-reports')) return route.fulfill({ json: bugs });
    return route.fulfill({ status: 404, json: { detail: `No answer for ${method} ${path}` } });
  });
  return { writes };
}

const at = (view: string) => `/projects/${PROJECT}/${view}`;

test('one list shows backend and workspace runs, each once and marked by kind (AC-14)', async ({ page }) => {
  await fakeBackend(page);
  await page.goto(at('executions'));
  const rows = page.getByRole('table').last().getByRole('row');
  await expect(rows).toHaveCount(6); // the header and five runs
  await expect(rows.nth(1)).toContainText('Workspace');
  await expect(rows.nth(1)).toContainText('Running');
  await expect(rows.nth(2)).toContainText('US02-TC01: Checkout');
  await expect(rows.nth(2)).toContainText('Product Bug');
  await expect(rows.nth(2)).toContainText('flaky');

  await expect(rows.nth(1).getByRole('link', { name: /Open the run/ })).toHaveAttribute('href', at('workspace/runs/ws-run'));
  await expect(rows.nth(2).getByRole('link', { name: /Open the run/ })).toHaveAttribute('href', at('executions/run-failed'));
  // A run of a backend batch also opens its batch.
  await expect(rows.nth(4).getByRole('link', { name: 'Batch' })).toHaveAttribute('href', at('batches/batch-1'));
});

test('the triage dialog shows the analysis as text, and drafts a bug report', async ({ page }) => {
  await fakeBackend(page);
  await page.goto(at('executions'));
  // The newest failed run is the second row, after the workspace run.
  await page.getByRole('table').last().getByRole('row').nth(2).getByRole('button', { name: 'Triage of US02-TC01: Checkout' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('The <b>cart</b> total is wrong');
  await expect(dialog).toContainText('91%');
  await expect(dialog).toContainText('expected 10, got 12');
  await dialog.getByRole('button', { name: 'Report bug' }).click();
  await expect(page).toHaveURL(`${at('bugs')}?report=bug-1`);
});

test('a role without delete rights sees no delete buttons', async ({ page }) => {
  await fakeBackend(page, { permissions: ['Executions.view'] });
  await page.goto(at('executions'));
  await expect(page.getByRole('row')).not.toHaveCount(0);
  await expect(page.getByRole('button', { name: /Delete/ })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Triage of US02-TC01: Checkout' }).first()).toBeVisible();
});

test('a finished backend run shows its steps and triage, and Rerun starts a new one (AC-11)', async ({ page }) => {
  const { writes } = await fakeBackend(page);
  await page.goto(at('executions/run-failed'));
  await expect(page.getByRole('heading', { level: 1 })).toContainText('run-fail');
  await expect(page.getByRole('list', { name: 'Steps of the run' })).toContainText('Jira sync');
  await expect(page.getByText('The <b>cart</b> total is wrong')).toBeVisible();
  // The screenshot file is gone, so the page says so (AC-3).
  await expect(page.getByText('Evidence is not available for this run.')).toBeVisible();

  await page.getByRole('button', { name: 'Rerun' }).click();
  await expect(page).toHaveURL(at('executions/run-new'));
  expect(writes).toContainEqual({ method: 'POST', path: `/projects/${PROJECT}/testcases/t2/execute`, body: null });
});

test('a passed run shows its last screenshot, or why it is gone (spec 0026, AC-16)', async ({ page }) => {
  await fakeBackend(page);
  const run = `/api/v1/projects/${PROJECT}/executions/run-passed`;
  let state = 'available';
  // A passed backend run saves no screenshot_path.
  await page.route(`**${run}`, (route) => route.fulfill({ json: { execution: saved('run-passed'), logs: [], timeline: [], artifacts: {}, report: {} } }));
  await page.route(`**${run}/files`, (route) => route.fulfill({
    json: {
      retention_days: 7,
      items: ['step-01.png', 'step-02.png'].map((name) => ({
        kind: 'screenshot', file_name: name, state, url: state === 'available' ? `${run}/screenshots/${name}` : null, size_bytes: 1, expires_at: null,
      })),
    },
  }));
  await page.route(`**${run}/screenshots/*`, (route) => route.fulfill({ contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"/>' }));

  await page.goto(at('executions/run-passed'));
  await expect(page.getByAltText('The last screenshot of the run')).toHaveAttribute('src', `${run}/screenshots/step-02.png`);
  await expect(page.getByText('Nothing was recorded.')).toHaveCount(1); // the video

  state = 'removed_age';
  await page.reload();
  await expect(page.getByText('Removed after 7 days')).toBeVisible();
  await expect(page.getByText('Nothing was recorded.')).toHaveCount(1);
});

test('a run with self healing is followed live, and the stream ends cleanly (AC-16)', async ({ page }) => {
  const running = {
    id: 'run-heal', test_case_id: 't1', test_case_title: 'Sign in', status: 'running', stage: 'heal_locators', outcome: 'running',
    message: 'Healing', locator_heals: [], script_heals: [], test_status: null, started_at: '2026-12-05T12:00:00Z',
    updated_at: '2026-12-05T12:00:00Z', finished_at: null,
  };
  await fakeBackend(page, {
    healing: [running],
    runStream: [
      { status: 'Running', log: 'Opening the page', progress: 40, stage: 'heal_locators', passed_count: 1, current_state: 'LOGIN' },
      { status: 'Self Healing', timeline: 'Healing locators', log: 'login button', healing: { outcome: 'running', locator_heals: [{ key: 'login_button', new_main_locator: '#login', status: 'applied' }], script_heals: [] } },
      { activity: { seq: 1, agent: 'SelfHealingAgent', message: 'Found a new locator', ai: true, at: '2026-12-05T12:00:01Z' } },
    ],
  });
  await page.goto(at('executions/run-heal'));
  await expect(page.getByRole('progressbar', { name: 'Self healing progress' })).toHaveAttribute('aria-valuenow', '40');
  await expect(page.getByText('Progress 40% (Healing locators)')).toBeVisible();
  await expect(page.getByText('login_button')).toBeVisible();
  await expect(page.getByText('Found a new locator')).toBeVisible();
  await expect(page.getByText('LOGIN', { exact: true })).toBeVisible();
});

test('a batch shows its progress and runs, offers its report, and reruns its test cases', async ({ page }) => {
  const { writes } = await fakeBackend(page, {
    batchStream: [
      { status: 'Running', progress: 50, total_tasks: 2, remaining_tasks: 1, passed_count: 1, etr: '30s' },
      { status: 'Completed', progress: 100, total_tasks: 2, remaining_tasks: 0, passed_count: 1, failed_count: 1 },
    ],
  });
  await page.goto(at('batches/batch-1'));
  await expect(page.getByRole('status').filter({ hasText: 'Finished' })).toBeVisible();
  await expect(page.getByText('(2 of 2 test cases)')).toBeVisible();
  await expect(page.getByRole('table')).toContainText('US02-TC01: Checkout');
  await expect(page.getByRole('link', { name: 'Batch report' })).toHaveAttribute('href', at('batches/batch-1/report'));

  await page.getByRole('button', { name: 'Rerun' }).click();
  await expect(page).toHaveURL(at('batches/batch-2'));
  expect(writes).toContainEqual({ method: 'POST', path: `/projects/${PROJECT}/batches/execute`, body: ['t1', 't2'] });
});

test('a report opens in a frame where its scripts do not run (AC-9)', async ({ page }) => {
  await fakeBackend(page);
  await page.goto(at('executions/run-failed/report'));
  const frame = page.frameLocator('iframe');
  await expect(frame.getByRole('heading', { name: 'Backend report' })).toBeVisible();
  await expect(page.locator('iframe')).toHaveAttribute('sandbox', /^(?!.*allow-scripts).*allow-same-origin/);
  await expect(frame.locator('body')).not.toHaveAttribute('data-ran', 'yes');
});

test('without a FastAPI report, the engine file of the run opens', async ({ page }) => {
  await fakeBackend(page, { noBackendReport: true });
  await page.goto(at('executions/run-failed/report'));
  await expect(page.frameLocator('iframe').getByRole('heading', { name: 'Engine report' })).toBeVisible();
  await expect(page.frameLocator('iframe').locator('body')).not.toHaveAttribute('data-ran', 'yes');
});

test('a bug draft is edited and submitted to Jira, saving the edits first', async ({ page }) => {
  const { writes } = await fakeBackend(page);
  await page.goto(`${at('bugs')}?report=bug-1`);
  const title = page.getByLabel('Title');
  await expect(title).toHaveValue('Cart total is wrong');
  await title.fill('Cart total adds tax twice');
  await page.getByRole('button', { name: 'Submit to Jira' }).click();
  await expect(page.getByText('Filed in Jira as SHOP-7')).toBeVisible();
  const patch = writes.find(({ method }) => method === 'PATCH');
  expect(patch?.body).toMatchObject({ title: 'Cart total adds tax twice', steps_to_reproduce: ['Add an item', 'Open the cart'] });
  expect(writes.at(-1)?.path).toBe(`/projects/${PROJECT}/bug-reports/bug-1/submit`);
  // A submitted report is not editable any more.
  await expect(page.getByRole('button', { name: 'Submit to Jira' })).toHaveCount(0);
});

test('a bug draft is dismissed with a reason, and an empty title is refused', async ({ page }) => {
  const { writes } = await fakeBackend(page);
  await page.goto(`${at('bugs')}?report=bug-1`);
  await page.getByLabel('Title').fill('  ');
  await page.getByRole('button', { name: 'Save draft' }).click();
  await expect(page.getByText('A bug report needs a title.')).toBeVisible();
  expect(writes.some(({ method }) => method === 'PATCH')).toBe(false);

  await page.getByRole('button', { name: 'Dismiss', exact: true }).click();
  await page.getByLabel('Reason (optional)').fill('Known issue');
  await page.getByRole('dialog').getByRole('button', { name: 'Dismiss' }).click();
  await expect(page.getByText('Dismissed: Known issue')).toBeVisible();
});

test('reports filter by user story and export the chosen run', async ({ page }) => {
  await fakeBackend(page);
  await page.goto(at('reports'));
  await expect(page.getByText('2 / 4')).toBeVisible();
  await page.getByLabel('User story').click();
  await page.getByRole('option', { name: 'US02' }).click();
  await expect(page.getByRole('status').filter({ hasText: '2 of 4 runs match.' })).toBeVisible();

  await page.getByLabel('Status').click();
  await page.getByRole('option', { name: 'Failed' }).click();
  // Newest first: the single failed run, not the batch.
  await expect(page.getByRole('link', { name: 'Download PDF' })).toHaveAttribute('href', `/api/v1/projects/${PROJECT}/executions/run-failed/pdf`);
  await expect(page.getByRole('link', { name: 'View the HTML report' })).toHaveAttribute('href', at('executions/run-failed/report'));
});

for (const theme of ['dark', 'light']) {
  test(`the new pages work at 1024 px and pass the accessibility check, ${theme} theme (AC-21)`, async ({ page }) => {
    test.setTimeout(90_000); // five pages, each scanned
    await page.setViewportSize({ width: 1024, height: 800 });
    await page.addInitScript((value) => localStorage.setItem('theme', value), theme);
    await fakeBackend(page);
    // Each page, and a heading that shows once its data is in.
    const pages = [
      ['executions', 'Run history'], ['executions/run-failed', 'Triage findings'], ['batches/batch-1', 'Runs of this batch'],
      ['bugs?report=bug-1', 'Bug reports'], ['reports', 'Export a report'],
    ];
    for (const [view, ready] of pages) {
      await page.goto(at(view));
      await expect(page.getByRole('heading', { name: ready })).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
      const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
      expect(violations.map(({ id, nodes }) => [view, id, nodes.map(({ html }) => html)])).toEqual([]);
      await page.screenshot({ path: test.info().outputPath(`${view.replace(/[/?=]/g, '-')}.png`), fullPage: true });
    }
  });
}
