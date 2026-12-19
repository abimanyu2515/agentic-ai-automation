import { readFile } from 'node:fs/promises';
import { type Page, expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

// Test cases and their review queue (spec 0014, AC-10, AC-11, AC-13, AC-16, AC-21).
// Needs only the app. Every answer of FastAPI is made up here, because test cases
// and scripts come from an LLM and no test may change real data.
const PROJECT = '22222222-2222-4222-8222-222222222222';
const EVERYTHING = [
  'TestCases.view', 'TestCases.create', 'TestCases.edit', 'TestCases.approve', 'TestCases.delete', 'Scenarios.view', 'Requirements.view',
  'Playwright.view', 'Playwright.create', 'Executions.create',
];

const requirement = (id: string, title: string) => ({
  id, title, requirement_id: id.toUpperCase(), requirement_title: title, description: `${title} works`, uploaded_at: '2026-12-01T10:00:00Z',
  priority: 'high', business_domain: 'general', jira_issue_key: null, jira_issue_url: null, release_id: 'r1',
});
const scenario = (id: string, requirement_id: string, approved = true) => ({
  id, requirement_id, scenario_ref_id: id.toUpperCase(), scenario_name: `Scenario ${id}`, description: '', priority: 'medium',
  path_type: 'happy_path', confidence: 0.9, approved, rejected: false, reviewer: null, approved_at: null,
  jira_issue_key: null, jira_issue_url: null, jira_sync_status: null,
});
const testCase = (id: string, scenario_id: string, change = {}) => ({
  id, scenario_id, test_case_ref_id: `${id.toUpperCase()}-REF`, title: `Case ${id}`, preconditions: [], steps: [`Open ${id}`, 'Sign in'],
  expected_result: `Result of ${id}`, priority: 'medium', status: 'pending', confidence: 0.8, evaluation_status: 'pending',
  evaluation_reason: null, playwright_script: null, script_validation_status: 'unverified', script_validation_attempts: 0,
  script_validation_completed_at: null, script_validation_diagnostic: null, jira_issue_key: null, jira_issue_url: null,
  jira_sync_status: null, test_data_sets: [], latest_script_heal: null, record_video: false, ...change,
});

interface Fake {
  permissions?: string[];
  /** These test cases cannot be saved. */
  broken?: string[];
  isSafe?: boolean;
}

async function fakeBackend(page: Page, { permissions = EVERYTHING, broken = [], isSafe = false }: Fake = {}) {
  let testCases: any[] = [
    testCase('t1', 's1'),
    testCase('t2', 's1', { evaluation_status: 'needs_review', title: '<img src=x onerror=alert(1)>' }),
    testCase('t3', 's4', {
      evaluation_status: 'approved', playwright_script: 'await page.goto(url);\nawait page.click("#old");', status: 'failed',
      script_validation_status: 'validated',
      latest_script_heal: {
        id: 'h1', test_case_id: 't3', status: 'suggested', old_script: 'await page.goto(url);\nawait page.click("#old");',
        new_script: 'await page.goto(url);\nawait page.click("#new");', rca_category: 'LOCATOR_CHANGED', root_cause_summary: 'The id changed',
        failing_step: 'Click', reason: 'Use the new id', execution_id: null, created_at: '2026-12-05T10:00:00Z', decided_by: null, decided_at: null,
      },
      test_data_sets: [{ email: 'a@b.c', password: 'x' }, { email: 'd@e.f', password: 'y' }],
    }),
    testCase('t4', 's2'),
    testCase('t5', 's3'),
  ];
  const writes: { method: string; path: string; body: any }[] = [];
  let release = () => {};
  const generated = new Promise<void>((resolve) => { release = resolve; });

  await page.context().addCookies([{ name: 'agentic_access', value: 'made-up', url: 'http://localhost' }]);
  await page.route('**/api/backend-status', (route) => route.fulfill({ json: { reachable: true } }));
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request();
    const method = request.method();
    const path = new URL(request.url()).pathname.replace('/api/v1', '');
    const body = method === 'GET' ? null : request.postDataJSON();
    if (method !== 'GET' && !path.startsWith('/auth')) writes.push({ method, path, body });
    const id = path.split('/').at(-1)!;

    if (path === '/auth/me') return route.fulfill({ json: { id: 'u1', email: 'a@b.c', full_name: 'Ada Tester', role: 'Tester', permissions } });
    if (path === '/auth/authorize') return route.fulfill({ json: { project_id: PROJECT } });
    if (path === '/auth/refresh') return route.fulfill({ json: {} });
    const project = {
      id: PROJECT, name: 'Shop', description: '', line_of_business: 'general', framework: 'playwright', created_at: '2026-12-01T10:00:00Z',
      target_url: null, is_safe_test_environment: isSafe,
    };
    if (path === '/projects') return route.fulfill({ json: [project] });
    if (path === `/projects/${PROJECT}`) return route.fulfill({ json: project });
    if (path.endsWith('/releases')) return route.fulfill({ json: [{ id: 'r1', name: 'Release 1', description: null, status: 'Active' }] });
    if (path.endsWith('/cycles')) return route.fulfill({ json: [] });
    if (path.endsWith('/requirements')) return route.fulfill({ json: [requirement('req-1', 'Login'), requirement('req-2', 'Checkout')] });
    if (path.endsWith('/scenarios')) return route.fulfill({ json: [scenario('s1', 'req-1'), scenario('s2', 'req-2'), scenario('s3', 'req-1', false), scenario('s4', 'req-1')] });
    if (path.includes('/agent-activity/')) return route.fulfill({ json: { steps: [] } });
    if (path.endsWith('/notes')) return route.fulfill({ json: method === 'GET' ? [] : { status: 'success' } });
    if (path.endsWith('/generate-testcases')) {
      await generated;
      const added = testCase('t9', 's1', { title: 'A new case' });
      testCases = [...testCases, added];
      return route.fulfill({ json: [added] });
    }
    if (path.endsWith('/testcases')) return route.fulfill({ json: testCases });
    if (path.includes('/script-heals/')) {
      testCases = testCases.map((item) => (item.id === 't3' ? { ...item, latest_script_heal: { ...item.latest_script_heal!, status: 'accepted' } } : item));
      return route.fulfill({ json: testCases.find((item) => item.id === 't3')!.latest_script_heal });
    }
    if (path.endsWith('/batches/execute')) return route.fulfill({ json: { status: 'started', batch_id: 'batch-1' } });
    if (path.endsWith('/execute')) return route.fulfill({ json: { status: 'started', execution_id: 'run-1' } });
    if (path.endsWith('/generate-script/jobs')) {
      const testCaseId = path.split('/').at(-3)!;
      testCases = testCases.map((item) => (item.id === testCaseId ? { ...item, playwright_script: 'await page.goto(url);' } : item));
      return route.fulfill({ status: 202, json: { job_id: 'j1', status: 'completed', error: null, error_status: null, test_case: testCases.find((item) => item.id === testCaseId) } });
    }
    if (method === 'PUT' && path.includes('/testcases/')) {
      if (broken.includes(id)) return route.fulfill({ status: 403, json: { detail: 'Not your test case' } });
      testCases = testCases.map((item) => (item.id === id ? { ...item, ...body } : item));
      return route.fulfill({ json: testCases.find((item) => item.id === id) });
    }
    if (method === 'DELETE' && path.includes('/testcases/')) {
      testCases = testCases.filter((item) => item.id !== id);
      return route.fulfill({ json: {} });
    }
    return route.fulfill({ status: 404, json: { detail: `No answer for ${method} ${path}` } });
  });
  return { writes, finishGenerating: () => release() };
}

// The first visit of a page compiles it in `next dev`.
test.setTimeout(120_000);

const at = (view: string) => `/projects/${PROJECT}/${view}`;
const row = (page: Page, name: string) => page.getByRole('row').filter({ has: page.getByRole('button', { name, exact: true }) });

test('the page shows the test cases of approved scenarios of one requirement', async ({ page }) => {
  await fakeBackend(page);
  await page.goto(at('test-cases'));
  await expect(row(page, 'Case t1')).toContainText('Pending');
  await expect(row(page, 'Case t3')).toContainText('Script suggestion');
  await expect(row(page, 'Case t3')).toContainText('Failed');
  // Another requirement, and a scenario that is not approved.
  for (const name of ['Case t4', 'Case t5']) await expect(row(page, name)).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Review queue (3)' })).toBeVisible();
  // The page no longer shows script validation.
  await expect(page.getByRole('columnheader', { name: 'Script', exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: /Write and check/ })).toHaveCount(0);
});

test('the queue lists what waits in every requirement, and keeps what could not be saved', async ({ page }) => {
  const { writes } = await fakeBackend(page, { broken: ['t2'] });
  await page.goto(at('test-cases/review'));
  for (const name of ['Case t1', 'Case t4']) await expect(row(page, name)).toBeVisible();
  await expect(row(page, '<img src=x onerror=alert(1)>')).toContainText('Needs review');
  await expect(row(page, 'Case t1')).toContainText('REQ-1: Login · Scenario s1');
  for (const name of ['Case t3', 'Case t5']) await expect(row(page, name)).toHaveCount(0);

  await page.goto(`${at('test-cases/review')}?requirement=req-2`);
  await page.getByRole('button', { name: 'Reject Case t4' }).click();
  await expect(page.getByText('Nothing waits for a decision')).toBeVisible();
  await expect(page.getByText('2 more in other requirements.')).toBeVisible();
  expect(writes.at(-1)!.body).toEqual({ evaluation_status: 'rejected' });

  await page.getByRole('button', { name: 'Show all requirements' }).click();
  await page.getByRole('checkbox', { name: 'Select all test cases' }).click();
  await page.getByRole('button', { name: 'Approve selected' }).click();
  await expect(page.getByText('1 of 2 could not be approved. Not your test case')).toBeVisible();
  await expect(row(page, 'Case t1')).toHaveCount(0);
  await expect(row(page, '<img src=x onerror=alert(1)>')).toContainText('Not saved: Not your test case');
  await expect(page.getByRole('checkbox', { name: 'Select <img src=x onerror=alert(1)>' })).toBeChecked();
  expect(writes.slice(1).map(({ body }) => body)).toEqual(Array(2).fill({ evaluation_status: 'approved' }));
});

test('a row opens to its steps, data, script repair, and actions', async ({ page }) => {
  const { writes } = await fakeBackend(page);
  await page.goto(at('test-cases'));
  await page.getByRole('button', { name: 'Case t3', exact: true }).press('Enter');
  await expect(page.getByText('Open t3')).toBeVisible();
  await expect(page.getByRole('region', { name: 'Generated test data for T3-REF' })).toContainText('d@e.f');
  await expect(page.getByRole('figure').filter({ hasText: 'New script' })).toContainText('added: await page.click("#new");');
  await page.getByRole('button', { name: 'Accept' }).click();
  await expect(row(page, 'Case t3')).toContainText('Script repaired');
  await expect(page.getByRole('link', { name: 'Edit in workspace' })).toHaveAttribute('href', `${at('workspace')}?test_case_id=t3`);

  await page.getByRole('button', { name: 'Edit', exact: true }).click();
  await page.getByLabel('Steps').fill('\n\n');
  await page.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByText('Write at least one step.')).toBeVisible();
  await page.getByLabel('Steps').fill('Open the shop\n\nPay');
  await page.getByLabel('Score (%)').fill('95');
  await page.getByRole('button', { name: 'Save' }).click();
  await expect(row(page, 'Case t3')).toContainText('95%');

  await page.getByRole('button', { name: 'Run with self healing' }).click();
  // The first visit of the run page compiles it.
  await expect(page).toHaveURL(at('executions/run-1'), { timeout: 60_000 });
  // The backend run page is in this app now (task 8). This fake knows no such run.
  await expect(page.getByText('Run not found')).toBeVisible();

  expect(writes.map(({ method, path, body }) => [method, path.split('/').slice(-2).join('/'), body])).toEqual([
    ['POST', 'h1/accept', null],
    ['PUT', 'testcases/t3', {
      title: 'Case t3', steps: ['Open the shop', 'Pay'], expected_result: 'Result of t3', evaluation_status: 'approved', confidence: 0.95,
    }],
    ['POST', 't3/execute', null],
  ]);
});

test('video is off until it is turned on for one test case', async ({ page }) => {
  const { writes } = await fakeBackend(page);
  await page.goto(at('test-cases'));
  await page.getByRole('button', { name: 'Case t3', exact: true }).click();
  const video = page.getByRole('checkbox', { name: 'Record video' });
  await expect(video).not.toBeChecked();
  await video.click();
  await expect(video).toBeChecked();
  await expect(video).toBeEnabled();
  expect(writes.at(-1)).toMatchObject({ method: 'PUT', body: { record_video: true } });
  expect(writes.at(-1)!.path).toContain('/testcases/t3');
});

test('an unapproved case blocks a batch, and scripts are written before it runs once approved', async ({ page }) => {
  const { writes } = await fakeBackend(page);
  await page.goto(at('test-cases'));
  await page.getByRole('checkbox', { name: 'Select Case t1' }).click();
  await page.getByRole('checkbox', { name: 'Select Case t3' }).click();
  // Spec 0015, AC-2: the backend refuses the whole batch, so it is named before any script is written.
  const backend = page.getByRole('button', { name: 'Run Selected on Backend' });
  await expect(backend).toBeDisabled();
  await expect(backend).toHaveAccessibleDescription('Approve these test cases before they run: Case t1.');

  await page.getByRole('button', { name: 'Case t1', exact: true }).click();
  await page.getByRole('button', { name: 'Approve Case t1' }).click();
  // A decided case leaves the selection, so it is chosen again.
  await expect(page.getByRole('checkbox', { name: 'Select Case t1' })).not.toBeChecked();
  await page.getByRole('checkbox', { name: 'Select Case t1' }).click();
  await expect(backend).toBeEnabled();
  await backend.click();
  await expect(page).toHaveURL(at('batches/batch-1'), { timeout: 60_000 });
  expect(writes.map(({ path, body }) => [path.split('/').slice(-2).join('/'), body])).toEqual([
    ['testcases/t1', { evaluation_status: 'approved' }],
    ['generate-script/jobs', { framework: 'playwright' }],
    ['batches/execute', ['t1', 't3']],
  ]);
});

test('one test case exports from its row, and several from the selection', async ({ page }) => {
  const { writes } = await fakeBackend(page);
  await page.goto(at('test-cases'));
  const save = async (name: string) => {
    const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name, exact: true }).click()]);
    return { name: download.suggestedFilename(), text: await readFile(await download.path(), 'utf8') };
  };
  const one = await save('Export Case t1');
  expect(one.name).toBe('test-case-T1-REF.csv');
  expect(one.text).toContain('"T1-REF","Case t1","","1. Open t1\n2. Sign in","Result of t1","REQ-1: Login","Scenario s1"');
  expect(one.text).not.toContain('Case t3');

  await expect(page.getByRole('button', { name: 'Export selected' })).toBeDisabled();
  await page.getByRole('checkbox', { name: 'Select Case t1' }).click();
  await page.getByRole('checkbox', { name: 'Select Case t3' }).click();
  const several = await save('Export selected');
  expect(several.name).toMatch(/^test-cases-\d{4}-\d{2}-\d{2}\.csv$/);
  for (const title of ['Case t1', 'Case t3']) expect(several.text).toContain(title);
  expect(several.text).not.toContain('<img');
  expect(writes).toEqual([]);
});

test('generation goes on when you leave', async ({ page }) => {
  const { finishGenerating } = await fakeBackend(page);
  await page.goto(at('test-cases'));
  await page.getByRole('button', { name: 'Generate & Evaluate Test Cases' }).click();
  await expect(page.getByRole('button', { name: 'Writing test cases' })).toBeDisabled();
  await page.getByRole('link', { name: 'Scenarios', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Scenarios', level: 1 })).toBeVisible();
  await page.getByRole('link', { name: 'Test Cases', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Writing test cases' })).toBeDisabled();
  finishGenerating();
  await expect(row(page, 'A new case')).toBeVisible();
});

test('the agents panel folds when the work finishes and opens again on a click', async ({ page }) => {
  const { finishGenerating } = await fakeBackend(page);
  await page.goto(at('test-cases'));
  await page.getByRole('button', { name: 'Generate & Evaluate Test Cases' }).click();
  const header = page.locator('summary').filter({ hasText: 'Agents Activity' });
  const body = page.getByText('marks a step reasoned by AI');
  await expect(body).toBeVisible();
  // Closing and opening it while it runs does not keep it open at the end.
  await header.click();
  await expect(body).toBeHidden();
  await header.click();
  await expect(body).toBeVisible();

  finishGenerating();
  await expect(header).toContainText('Finished');
  await expect(body).toBeHidden();
  await header.click();
  await expect(body).toBeVisible();
});

test('a role that may only look can export and do nothing else', async ({ page }) => {
  await fakeBackend(page, { permissions: ['TestCases.view', 'Scenarios.view', 'Requirements.view'] });
  await page.goto(at('test-cases'));
  await page.getByRole('button', { name: 'Case t3', exact: true }).click();
  await expect(page.getByText('Open t3')).toBeVisible();
  const main = page.getByRole('main');
  for (const name of [/Generate/, /Approve/, /Reject/, /Run/, /Accept/, 'Edit', 'Delete', 'Add comment']) {
    await expect(main.getByRole('button', { name })).toHaveCount(0);
  }
  await expect(main.getByRole('checkbox', { name: 'Record video' })).toHaveCount(0);
  await main.getByRole('checkbox', { name: 'Select Case t3' }).click();
  await expect(main.getByRole('button', { name: 'Export selected' })).toBeEnabled();
  await expect(main.getByRole('link', { name: /workspace|Review queue/ })).toHaveCount(0);
});

test('a role that may run but not write scripts is told why, and nothing starts', async ({ page }) => {
  const { writes } = await fakeBackend(page, {
    permissions: ['TestCases.view', 'TestCases.edit', 'Scenarios.view', 'Requirements.view', 'Executions.create'],
  });
  await page.goto(at('test-cases'));
  const main = page.getByRole('main');
  // No Playwright.view: the workspace button is hidden.
  await expect(main.getByRole('button', { name: 'Run Selected Batch' })).toHaveCount(0);
  // TestCases.edit without TestCases.approve: no decisions (spec 0015, AC-6).
  await expect(main.getByRole('button', { name: /Approve|Reject/ })).toHaveCount(0);
  const backend = main.getByRole('button', { name: 'Run Selected on Backend' });

  await page.getByRole('checkbox', { name: 'Select Case t3' }).click();
  await expect(backend).toBeEnabled();
  await page.getByRole('checkbox', { name: 'Select Case t1' }).click();
  await expect(backend).toBeDisabled();
  // t1 waits for review, which comes before its missing script (spec 0015, AC-2).
  await expect(backend).toHaveAccessibleDescription('Approve these test cases before they run: Case t1.');

  // No Playwright.create: no test data on a row, even with TestCases.edit.
  await page.getByRole('button', { name: 'Case t3', exact: true }).click();
  await expect(page.getByText('Open t3')).toBeVisible();
  await expect(main.getByRole('button', { name: 'Generate test data' })).toHaveCount(0);
  expect(writes).toEqual([]);
});

for (const theme of ['dark', 'light'] as const) {
  test(`both pages are accessible at 1024 px in the ${theme} theme`, async ({ page }) => {
    await page.setViewportSize({ width: 1024, height: 800 });
    await page.addInitScript((value) => localStorage.setItem('theme', value), theme);
    await fakeBackend(page, { isSafe: true });
    for (const [view, name] of [['test-cases', 'Case t3'], ['test-cases/review', 'Case t1']]) {
      await page.goto(at(view));
      await page.getByRole('button', { name, exact: true }).click();
      await expect(page.getByLabel('Review comment')).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
      expect(await page.locator('[data-slot=table-container]').first().evaluate((box) => box.scrollWidth - box.clientWidth)).toBeLessThanOrEqual(0);
      const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
      expect(violations.map(({ id, nodes }) => [id, nodes.map(({ html }) => html)])).toEqual([]);
      await page.screenshot({ path: test.info().outputPath(`${view.replace('/', '-')}.png`), fullPage: true });
    }
  });
}
