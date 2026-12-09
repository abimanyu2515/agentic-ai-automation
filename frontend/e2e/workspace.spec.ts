import { type APIRequestContext, type Page, expect, test } from '@playwright/test';

// Login, permissions, and runs of the workspace (spec 0014, AC-4 to AC-8, AC-15).
// Needs FastAPI with the seeded development users, and the app:
//   uvicorn backend.main:app --port 8000
//   pnpm dev
//   pnpm test:e2e workspace.spec.ts
// Each test makes its own project.
const USERS = {
  manager: ['pm@agenticai.com', 'pmpassword'],
  tester: ['tester@agenticai.com', 'testerpassword'],
  stakeholder: ['stakeholder@agenticai.com', 'stakeholderpassword'],
} as const;
const CASE_ID = '33333333-3333-4333-8333-333333333333';
const SCRIPT = `
await page.setContent('<h1>Hello</h1>');
await screenshot('hello');
await page.waitForTimeout(4000);
`;

test.setTimeout(120_000);

async function signIn(request: APIRequestContext, user: keyof typeof USERS) {
  const [email, password] = USERS[user];
  const response = await request.post('/api/v1/auth/login', { data: { email, password } });
  expect(response.ok()).toBeTruthy();
}

async function createProject(request: APIRequestContext): Promise<string> {
  const name = `Workspace e2e ${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
  const response = await request.post('/api/v1/projects', {
    data: {
      name, description: 'Created by the workspace browser test', framework: 'playwright',
      target_url: `https://${name.toLowerCase().replace(/\W/g, '')}.example.com`, line_of_business: 'general',
    },
  });
  expect(response.ok(), await response.text()).toBeTruthy();
  return (await response.json()).id;
}

/** Test cases come from an LLM, so FastAPI's answers about them are made up. The run is real. */
async function fakeTestCase(page: Page) {
  await page.route('**/api/v1/projects/*/testcases', (route) => route.fulfill({ json: [{ id: CASE_ID, title: 'Say hello' }] }));
  await page.route('**/api/v1/playwright/workspace?*', (route) =>
    route.fulfill({
      json: route.request().url().includes('test_case_ids')
        ? { test_cases: [{ id: CASE_ID, title: 'Say hello', playwright_script: SCRIPT, is_frozen: true, is_approved: true }] }
        : { playwright_script: SCRIPT, is_frozen: true, is_approved: true, scenario: null },
    }));
}

test('a page without a login goes to the login page, then back, and no token reaches the scripts', async ({ page }) => {
  await page.goto('/projects/some-project/workspace?test_cycle_id=c1');
  await expect(page).toHaveURL(/\/login\?next=/);

  await page.getByLabel('Email').fill(USERS.tester[0]);
  await page.getByLabel('Password').fill('wrong');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.locator('form [role=alert]')).toHaveText('Invalid email or password');

  await page.getByLabel('Password').fill(USERS.tester[1]);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page).toHaveURL(/\/projects\/some-project\/workspace\?test_cycle_id=c1$/);
  expect(await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }))).not.toMatch(/eyJ|token/i);
  expect(await page.evaluate(() => document.cookie)).not.toContain('agentic');
});

test('pages on 127.0.0.1 move to localhost', async ({ page, baseURL }) => {
  await page.goto(`${baseURL!.replace('localhost', '127.0.0.1')}/login`);
  await expect(page).toHaveURL(`${baseURL}/login`);
});

test('starting a run needs a login, the permission, and the project', async ({ request, playwright, baseURL }) => {
  await signIn(request, 'manager');
  const projectId = await createProject(request);
  const start = (context: APIRequestContext) => context.post('/api/execute', { data: { script: SCRIPT, projectId } });

  const contexts = await Promise.all([1, 2, 3].map(() => playwright.request.newContext({ baseURL })));
  const [anonymous, stakeholder, outsider] = contexts;
  await signIn(stakeholder, 'stakeholder');
  await signIn(outsider, 'tester');
  expect((await start(anonymous)).status()).toBe(401);
  expect((await start(stakeholder)).status()).toBe(403);
  expect((await start(outsider)).status()).toBe(403);
  expect((await outsider.get(`/api/status?projectId=${projectId}`)).status()).toBe(403);

  const status = await (await request.get(`/api/status?projectId=${projectId}`)).json();
  expect(status).toMatchObject({ executions: [], queue: [], current: null, workspaceIds: [] });
  await Promise.all(contexts.map((context) => context.dispose()));
});

test('a run goes from the picker to its evidence, and stays closed to others', async ({ page, playwright, baseURL }) => {
  await signIn(page.request, 'manager');
  const projectId = await createProject(page.request);
  await fakeTestCase(page);

  // No test case chosen: nothing to run, and no demo script
  await page.goto(`/?project_id=${projectId}`);
  await expect(page).toHaveURL(`/projects/${projectId}/workspace`);
  const run = page.getByRole('button', { name: 'Execute Script' });
  await expect(run).toBeDisabled();
  await page.getByLabel('Test case').selectOption({ label: 'Say hello' });
  await expect(page).toHaveURL(new RegExp(`test_case_id=${CASE_ID}`));
  await expect(run).toBeEnabled();

  const started = page.waitForResponse('**/api/execute');
  await run.click();
  const { executionId } = await (await started).json();

  // Live, through one stream
  await page.goto(`/execution/${executionId}`);
  await expect(page).toHaveURL(`/projects/${projectId}/workspace/runs/${executionId}`);
  await page.getByRole('tab', { name: 'Browser' }).click();
  await expect(page.getByAltText('Browser view')).toBeVisible();
  await expect(page.getByText('Workspace run, status Passed')).toBeVisible({ timeout: 60_000 });

  // Evidence needs the login
  const { screenshots } = (await (await page.request.get(`/api/status?id=${executionId}`)).json()).artifacts;
  const addresses = [
    `/api/status?id=${executionId}`, `/api/stream?id=${executionId}`, `/api/artifacts/${executionId}`,
    `/api/artifacts/${executionId}/report`, `/api/artifacts/${executionId}/screenshot/${screenshots[0]}`,
  ];
  const anonymous = await playwright.request.newContext({ baseURL });
  const outsider = await playwright.request.newContext({ baseURL });
  await signIn(outsider, 'tester');
  for (const address of addresses) {
    expect((await anonymous.get(address)).status(), address).toBe(401);
    expect((await outsider.get(address)).status(), address).toBe(403);
    if (!address.includes('stream')) expect((await page.request.get(address)).status(), address).toBe(200);
  }
  expect((await page.request.get(`/artifacts/${executionId}/report.html`)).status()).toBe(404);
  await anonymous.dispose();
  await outsider.dispose();

  // The report runs no script, also at its own address
  const report = await page.goto(`/api/artifacts/${executionId}/report`);
  expect(report!.headers()['content-security-policy']).toContain("script-src 'none'");
});

test('a link from the old UI asks before it runs', async ({ page }) => {
  await signIn(page.request, 'manager');
  const projectId = await createProject(page.request);
  await fakeTestCase(page);
  const starts: string[] = [];
  page.on('request', (request) => request.url().endsWith('/api/execute') && starts.push(request.url()));

  const link = `/?project_id=${projectId}&test_case_ids=${CASE_ID}&test_cycle_id=&auto_run=1`;
  await page.goto(link);
  const question = page.getByRole('alertdialog');
  await expect(question).toContainText('Run these test cases?');
  await question.getByRole('button', { name: 'Cancel' }).click();
  await expect(question).toBeHidden();
  await expect(page).not.toHaveURL(/auto_run/);
  await page.reload();
  await expect(page.getByText('Batch queue, 1 test case')).toBeVisible();
  await expect(question).toBeHidden();
  expect(starts).toEqual([]);

  await page.goto(link);
  await question.getByRole('button', { name: 'Run', exact: true }).click();
  await expect(page.getByText('completed', { exact: true })).toBeHidden();
  await expect(page.getByText('Passed', { exact: true })).toBeVisible({ timeout: 60_000 });
  expect(starts).toHaveLength(1);
});

test('an expired login is refreshed without the user noticing', async ({ page, context, baseURL }) => {
  await signIn(page.request, 'manager');
  const projectId = await createProject(page.request);
  await fakeTestCase(page);
  await page.goto(`/projects/${projectId}/workspace?test_case_id=${CASE_ID}`);
  await expect(page.getByRole('button', { name: 'Execute Script' })).toBeEnabled();

  await context.addCookies([{ name: 'agentic_access', value: 'expired', url: baseURL!, httpOnly: true, sameSite: 'Lax' }]);
  const refreshed = page.waitForResponse((response) => response.url().endsWith('/auth/refresh'));
  expect((await refreshed).status()).toBe(200);
  await expect(page.getByText('could not be loaded')).toBeHidden();

  // Now both run out: a notice, and the page stays
  await context.clearCookies();
  await expect(page.getByText('Your login ended.')).toBeVisible();
  await expect(page.getByLabel('Test case')).toHaveValue(CASE_ID);
});
