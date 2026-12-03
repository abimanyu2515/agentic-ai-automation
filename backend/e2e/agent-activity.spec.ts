import { test, expect, type Page } from '@playwright/test';

// The live "What the agents are doing" panel on Generate Test Cases. Every API
// call is mocked, so the test needs the served frontend only and saves nothing:
//   uvicorn backend.main:app --port 8000
//   npx playwright test e2e/agent-activity.spec.ts --project=chromium
const BASE_URL = process.env.OBJREPO_BASE_URL || 'http://127.0.0.1:8000';
const PROJECT_ID = 'a0000000-0000-4000-8000-000000000021';
const REQUIREMENT_ID = 'b0000000-0000-4000-8000-000000000021';
const SCENARIO_ID = 'c0000000-0000-4000-8000-000000000021';
const EXECUTION_ID = 'e0000000-0000-4000-8000-000000000021';
const NOW = '2026-12-03T05:56:35+00:00';

const STEPS = [
  { seq: 1, agent: 'Test Case Designer', ai: false, at: NOW, message: 'Designing test cases for 7 scenario(s): 2 LLM batch(es) of up to 5 · 2 parallel worker(s)' },
  { seq: 2, agent: 'Test Case Designer', ai: true, at: NOW, message: 'Generated 5 test case(s), 32 steps · priority: 3 high, 2 medium · LLM 14.2 s · 5/7 scenarios done' },
  { seq: 3, agent: 'Evaluator', ai: false, at: NOW, message: '<img src=x onerror="window.hacked=1"> Evaluating 7 test case(s)' },
];
const LAST_STEP = { seq: 4, agent: 'Evaluator', ai: true, at: NOW, message: 'Scored 7 test case(s): confidence avg 0.86 (relevance 0.91, completeness 0.81) · 7 need review · 0 rejected below relevance 0.30' };

async function openApp(page: Page, view: string, approved = false) {
  const run = { header: '', headers: [] as string[], polled: [] as string[], finished: false, finish: (_ok: boolean) => {} };
  const settled = new Promise<boolean>((resolve) => { run.finish = resolve; });
  const user = { id: PROJECT_ID, email: 'qa@example.test', full_name: 'QA', role: 'Project Manager', permissions: ['Requirements.create', 'Scenarios.create', 'TestCases.create', 'TestCases.edit', 'Playwright.create', 'Executions.create'] };
  const project = { id: PROJECT_ID, name: 'Activity', description: '', framework: 'playwright', target_url: 'https://activity.example.test', is_safe_test_environment: true, created_at: NOW };
  const requirement = { id: REQUIREMENT_ID, title: 'Login', description: 'Users log in', priority: 'high', business_domain: 'auth', uploaded_at: NOW, attachments: [] };
  const scenario = {
    id: SCENARIO_ID, requirement_id: REQUIREMENT_ID, scenario_ref_id: 'US01', scenario_name: 'Login', description: 'Log in',
    priority: 'high', confidence: 0.9, approved: true, rejected: false, generated_at: NOW, path_type: 'happy_path', tags: [],
  };
  const testCase = {
    id: 'd0000000-0000-4000-8000-000000000021', scenario_id: SCENARIO_ID, test_case_ref_id: 'US01-TC01', title: 'Login works',
    preconditions: [], steps: ['Open the login page'], expected_result: 'The dashboard opens', priority: 'high', status: 'draft',
    confidence: 0.86, evaluation_status: approved ? 'approved' : 'needs_review', playwright_script: null, generated_at: NOW, test_data_sets: [], script_validation_status: 'running',
  };
  let job: Record<string, unknown> = { job_id: 'job', status: 'running' };

  await page.route('**/api/v1/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace('/api/v1', '');
    if (route.request().method() === 'POST' && /generate-(testcases|scenarios|testdata|testdata-tests)$|\/import(-jira)?$/.test(path)) {
      run.header = route.request().headers()['x-activity-id'];
      const ok = await settled;
      run.finished = true;
      const json = path.endsWith('/generate-scenarios') ? [scenario] : [testCase];
      return route.fulfill(ok ? { json } : { status: 500, json: { detail: 'model unavailable' } });
    }
    // Scripts are written by a job or batch that outlives its start request.
    if (/generate-script\/jobs$|\/validate-scripts$/.test(path)) {
      run.header = route.request().headers()['x-activity-id'];
      run.headers.push(run.header);
      void settled.then((ok) => {
        run.finished = true;
        job = { job_id: 'job', status: ok ? 'completed' : 'failed', error: 'model unavailable', test_case: testCase };
        testCase.script_validation_status = 'validated';
      });
      return route.fulfill({ status: 202, json: job });
    }
    if (path.includes('/script-generation-jobs/')) return route.fulfill({ json: job });
    if (path.includes('/agent-activity/')) {
      run.polled.push(path.split('/').pop()!);
      const after = Number(new URL(route.request().url()).searchParams.get('after'));
      const steps = run.finished ? [...STEPS, LAST_STEP] : STEPS;
      return route.fulfill({ json: { steps: steps.filter((step) => step.seq > after) } });
    }
    if (path === '/auth/me') return route.fulfill({ json: user });
    if (path === '/projects') return route.fulfill({ json: [project] });
    if (path === `/projects/${PROJECT_ID}`) return route.fulfill({ json: project });
    if (path.endsWith('/requirements')) return route.fulfill({ json: [requirement] });
    if (path.endsWith('/scenarios')) return route.fulfill({ json: [scenario] });
    if (path.endsWith('/testcases')) return route.fulfill({ json: run.finished || approved ? [testCase] : [] });
    return route.fulfill({ json: [] });
  });
  await page.addInitScript(({ user, projectId }) => {
    sessionStorage.setItem('access_token', 'mock');
    sessionStorage.setItem('refresh_token', 'mock');
    sessionStorage.setItem('user', JSON.stringify(user));
    localStorage.setItem('active_project_id', projectId);
  }, { user, projectId: PROJECT_ID });

  await page.goto(`${BASE_URL}/`);
  await page.waitForFunction(
    () => (window as Window & { appInstance?: { startingUp?: boolean } }).appInstance?.startingUp === false,
  );
  await page.evaluate((view) => { window.location.hash = `#/${view}`; }, view);
  await expect(page.locator(`#${view}-view`)).toHaveClass(/\bactive\b/);
  return run;
}

async function openTestCases(page: Page, approved = false) {
  const run = await openApp(page, 'testcases', approved);
  await page.locator('#tc-req-select').selectOption(REQUIREMENT_ID);
  return run;
}

test('agent steps appear while test cases are generated and collapse when done', async ({ page }) => {
  const run = await openTestCases(page);
  await page.locator('#btn-generate-testcases').click();

  const panel = page.locator('#testcases-agent-activity .agent-activity');
  const rows = panel.locator('.agent-activity-step');
  await expect(rows).toHaveCount(3);
  await expect(panel).toContainText('3 steps');
  await expect(panel.getByRole('status')).toHaveText('Running');
  // Newest first, with the AI mark only on reasoned steps, and text never parsed as HTML.
  await expect(rows.nth(0)).toContainText('<img src=x');
  await expect(rows.nth(0).locator('.agent-activity-ai')).toHaveCount(0);
  await expect(rows.nth(1)).toContainText('5/7 scenarios done');
  await expect(rows.nth(1)).toContainText('(reasoned by AI)');
  expect(await page.evaluate(() => (window as Window & { hacked?: number }).hacked)).toBeUndefined();
  // Right of the content while running, above it on a narrow screen.
  const list = page.locator('#testcases-list-container');
  const box = async (locator: typeof list) => (await locator.boundingBox())!;
  expect((await box(panel)).x).toBeGreaterThanOrEqual((await box(list)).x + (await box(list)).width);
  if (process.env.ACTIVITY_SCREENSHOT) await page.screenshot({ path: `${process.env.ACTIVITY_SCREENSHOT}-running.png` });
  await page.setViewportSize({ width: 900, height: 720 });
  expect((await box(panel)).y + (await box(panel)).height).toBeLessThanOrEqual((await box(list)).y);
  await page.setViewportSize({ width: 1280, height: 720 });

  run.finish(true);
  await expect(panel.getByRole('status')).toHaveText('Finished');
  await expect(panel).toContainText('4 steps');
  await expect(panel).not.toHaveAttribute('open');
  await expect(list).toContainText('Login works');
  await expect(panel).toContainText('What the agents did');
  // Collapsed, it gives the table its full width back.
  expect((await box(list)).x + (await box(list)).width).toBeCloseTo((await box(panel)).x + (await box(panel)).width, 0);
  expect((await box(panel)).y + (await box(panel)).height).toBeLessThanOrEqual((await box(list)).y);
  if (process.env.ACTIVITY_SCREENSHOT) await page.screenshot({ path: `${process.env.ACTIVITY_SCREENSHOT}-done.png` });
  expect(run.header).toMatch(/^[0-9a-f-]{36}$/);
  expect(new Set(run.polled)).toEqual(new Set([run.header]));

  await panel.locator('summary').click();
  await expect(rows.first()).toContainText('confidence avg 0.86');
  const polls = run.polled.length;
  await page.waitForTimeout(1500);
  expect(run.polled.length).toBe(polls); // polling stopped
});

test('the steps stay open when generation fails', async ({ page }) => {
  const run = await openTestCases(page);
  page.on('dialog', (dialog) => dialog.accept());
  await page.locator('#btn-generate-testcases').click();
  const panel = page.locator('#testcases-agent-activity .agent-activity');
  await expect(panel.locator('.agent-activity-step')).toHaveCount(3);

  run.finish(false);
  await expect(panel.getByRole('status')).toHaveText('Stopped with an error');
  await expect(panel).toHaveAttribute('open');
});

// Every page that starts agents shows its own panel, right of its content.
for (const { name, view, start } of [
  {
    name: 'generating scenarios',
    view: 'scenarios',
    start: async (page: Page) => {
      await page.locator('#btn-generate-scenarios').click();
      await page.locator('#btn-confirm-sc-append').click();
    },
  },
  {
    name: 'importing a requirement file',
    view: 'requirements',
    start: (page: Page) => page.locator('#import-req-file').setInputFiles({ name: 'reqs.txt', mimeType: 'text/plain', buffer: Buffer.from('Users log in') }),
  },
  {
    name: 'importing a Jira story',
    view: 'requirements',
    start: async (page: Page) => {
      await page.locator('#jira-story-key-input').fill('QA-101');
      await page.locator('#btn-import-jira-story').click();
    },
  },
  { name: 'running TestDataAgent', view: 'testdatagent', start: (page: Page) => page.locator('#btn-run-testdata-agent').click() },
]) {
  test(`${name} shows the agent steps beside the page`, async ({ page }) => {
    const run = await openApp(page, view);
    page.on('dialog', (dialog) => dialog.accept());
    await start(page);

    const panel = page.locator(`#${view}-agent-activity .agent-activity`);
    const main = page.locator(`#${view}-view .agent-activity-main`);
    await expect(panel.locator('.agent-activity-step')).toHaveCount(3);
    const [panelBox, mainBox] = [(await panel.boundingBox())!, (await main.boundingBox())!];
    expect(panelBox.x).toBeGreaterThanOrEqual(mainBox.x + mainBox.width);
    if (process.env.ACTIVITY_SCREENSHOT) await page.screenshot({ path: `${process.env.ACTIVITY_SCREENSHOT}-${view}.png` });

    run.finish(true);
    await expect(panel.getByRole('status')).toHaveText('Finished');
    await expect(panel).not.toHaveAttribute('open');
    const bar = (await panel.boundingBox())!;
    expect(bar.y + bar.height).toBeLessThanOrEqual((await main.boundingBox())!.y);
    if (process.env.ACTIVITY_SCREENSHOT) await page.screenshot({ path: `${process.env.ACTIVITY_SCREENSHOT}-${view}-done.png` });
    expect(run.header).toMatch(/^[0-9a-f-]{36}$/);
    expect(new Set(run.polled)).toEqual(new Set([run.header]));
  });
}

for (const { name, start } of [
  {
    name: 'generating one script',
    start: async (page: Page) => {
      await page.locator('#testcases-list-container').getByText('Login works').first().click();
      await page.locator('#testcases-list-container').getByRole('button', { name: 'Generate Script' }).click();
    },
  },
  { name: 'validating scripts of all approved test cases', start: (page: Page) => page.locator('#btn-generate-all-scripts').click() },
  {
    name: 'generating missing scripts before a batch run',
    start: async (page: Page) => {
      await page.locator('#testcases-list-container .tc-checkbox').first().check();
      await page.locator('#btn-run-selected-backend-batch').click();
    },
  },
]) {
  test(`${name} shows steps until the background work ends`, async ({ page }) => {
    const run = await openTestCases(page, true);
    page.on('dialog', (dialog) => dialog.accept());
    await start(page);

    const panel = page.locator('#testcases-agent-activity .agent-activity');
    await expect(panel.locator('.agent-activity-step')).toHaveCount(3);
    await expect(panel.getByRole('status')).toHaveText('Running');
    if (process.env.ACTIVITY_SCREENSHOT) await page.screenshot({ path: `${process.env.ACTIVITY_SCREENSHOT}-${name.replaceAll(' ', '-')}.png` });

    run.finish(true);
    await expect(panel.locator('.agent-activity-state')).toHaveText('Finished', { timeout: 15000 });
    await expect(panel.locator('.agent-activity-step')).toHaveCount(4);
    expect(run.headers).toHaveLength(1);
    expect(new Set(run.polled)).toEqual(new Set(run.headers));
  });
}

test('a failed script job keeps the steps open', async ({ page }) => {
  const run = await openTestCases(page, true);
  page.on('dialog', (dialog) => dialog.accept());
  await page.locator('#testcases-list-container').getByText('Login works').first().click();
  await page.locator('#testcases-list-container').getByRole('button', { name: 'Generate Script' }).click();
  const panel = page.locator('#testcases-agent-activity .agent-activity');
  await expect(panel.locator('.agent-activity-step')).toHaveCount(3);

  run.finish(false);
  await expect(panel.getByRole('status')).toHaveText('Stopped with an error', { timeout: 15000 });
  await expect(panel).toHaveAttribute('open');
});

// A single run already streams its events, so its steps arrive on that stream.
const RUN_STEPS = [
  { seq: 1, agent: 'Test Runner', ai: false, at: NOW, message: 'Running 1 script(s) in Playwright: 42 lines · axe accessibility scan on' },
  { seq: 2, agent: 'Test Runner', ai: false, at: NOW, message: '"Login works": failed in 12.4 s · saved screenshot, trace' },
  { seq: 3, agent: 'Failure Analyst', ai: true, at: NOW, message: '"Login works": Flaky Test / Automation Issue · confidence 0.88 · flaky score 0.20 · 4 evidence line(s) · LLM 6.1 s' },
  { seq: 4, agent: 'Self Healer', ai: false, at: NOW, message: 'Applied heal for login_page.login_button (deterministic, confidence 0.93)' },
];
for (const { name, last, state } of [
  { name: 'a finished run', last: { status: 'Completed', timeline: 'Done', log: 'ok', artifact: { status: 'failed' } }, state: 'Finished' },
  { name: 'a run that broke', last: { status: 'Completed', timeline: 'Error', log: 'boom' }, state: 'Stopped with an error' },
  { name: 'a lost connection', last: null, state: 'Connection lost' },
]) {
  test(`the live run page shows the agent steps of ${name}`, async ({ page }) => {
    await openApp(page, 'testcases', true);
    const events = [
      { status: 'Running', timeline: 'Running', log: 'npx playwright test' },
      ...RUN_STEPS.map((activity) => ({ status: 'Activity', activity })),
      ...(last ? [last] : []),
    ];
    await page.route('**/execution-stream', (route) => route.fulfill({
      contentType: 'text/event-stream', body: events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join(''),
    }));
    // The page follows the live stream of a run whose saved healing record is still running.
    await page.route(`**/healing-runs/${EXECUTION_ID}`, (route) => route.fulfill({
      json: { execution_id: EXECUTION_ID, test_case_id: 'd0000000-0000-4000-8000-000000000021', test_case_title: 'Login works', status: 'running' },
    }));
    await page.evaluate((id) => { window.location.hash = `#/execution/${id}`; }, EXECUTION_ID);

    const panel = page.locator('#execution-agent-activity .agent-activity');
    await expect(panel.getByRole('status')).toHaveText(state);
    await expect(panel).toHaveAttribute('open'); // the steps are what this page is for
    await expect(panel.locator('.agent-activity-step')).toHaveCount(4);
    await expect(panel.locator('.agent-activity-step').first()).toContainText('Self Healer');
    await expect(panel.locator('.agent-activity-ai').nth(1)).toBeVisible();
    const [panelBox, mainBox] = [(await panel.boundingBox())!, (await page.locator('#execution-observer-body .agent-activity-main').boundingBox())!];
    expect(panelBox.x).toBeGreaterThanOrEqual(mainBox.x + mainBox.width);
    if (process.env.ACTIVITY_SCREENSHOT) await page.screenshot({ path: `${process.env.ACTIVITY_SCREENSHOT}-${name.replaceAll(' ', '-')}.png` });
  });
}
