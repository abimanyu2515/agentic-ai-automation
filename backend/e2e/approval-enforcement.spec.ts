import { test, expect, type APIRequestContext, type Page } from '@playwright/test';

// Browser tests for approval enforcement (spec 0015, AC-2, AC-6, AC-7, AC-10).
// Needs the backend running with the seeded development users, for example:
//   uvicorn backend.main:app --port 8000
//   OBJREPO_BASE_URL=http://127.0.0.1:8000 npx playwright test e2e/approval-enforcement.spec.ts --project=chromium
const BASE_URL = process.env.OBJREPO_BASE_URL || 'http://127.0.0.1:8000';
const API = `${BASE_URL}/api/v1`;

test.setTimeout(120_000);

type Session = { access_token: string; refresh_token: string; user: { id: string } };

async function signIn(request: APIRequestContext, email: string, password: string): Promise<Session> {
  const login = await request.post(`${API}/auth/login`, { data: { email, password } });
  expect(login.ok()).toBeTruthy();
  return login.json();
}

// A real project and requirement that the Tester and the Project Manager can both open.
async function createProject(request: APIRequestContext) {
  const admin = await signIn(request, 'admin@agenticai.com', 'admin123');
  const headers = { Authorization: `Bearer ${admin.access_token}` };
  const suffix = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
  const project = await request.post(`${API}/projects`, {
    headers,
    data: {
      name: `Approval e2e ${suffix}`, description: 'Created by the approval browser test',
      framework: 'playwright', target_url: `https://approval-${suffix}.example.test`,
    },
  });
  expect(project.ok()).toBeTruthy();
  const projectId = (await project.json()).id;
  const requirement = await request.post(`${API}/projects/${projectId}/requirements`, {
    headers, data: { title: 'Login', description: 'Users log in', priority: 'high', business_domain: 'auth' },
  });
  expect(requirement.ok()).toBeTruthy();

  const roles: { id: string; name: string }[] = await (await request.get(`${API}/admin/roles`, { headers })).json();
  const tester = await signIn(request, 'tester@agenticai.com', 'testerpassword');
  const manager = await signIn(request, 'pm@agenticai.com', 'pmpassword');
  for (const [session, name] of [[tester, 'Tester'], [manager, 'Project Manager']] as const) {
    const assigned = await request.post(`${API}/projects/${projectId}/users`, {
      headers, data: { user_id: session.user.id, role_id: roles.find((role) => role.name === name)!.id },
    });
    expect(assigned.ok()).toBeTruthy();
  }
  return { projectId, requirementId: (await requirement.json()).id, tester, manager };
}

const SCENARIO_ID = 'c0000000-0000-4000-8000-000000000015';
const WAITING_ID = 'd0000000-0000-4000-8000-000000000015';
const APPROVED_ID = 'd0000000-0000-4000-8000-000000000016';
const APPROVED_AT = '2026-12-04T09:30:00Z';

// Generating test cases needs an LLM, so the two lists and the decision are served.
async function serveTestCases(page: Page, requirementId: string) {
  const now = new Date().toISOString();
  const scenario = {
    id: SCENARIO_ID, requirement_id: requirementId, scenario_ref_id: 'US01', scenario_name: 'Login',
    description: 'Log in', priority: 'high', confidence: 0.9, approved: true, rejected: false,
    reviewer: 'Priya Reviewer', approved_at: APPROVED_AT, generated_at: now, path_type: 'happy_path', tags: [],
  };
  const testCase = (id: string, title: string, approved: boolean) => ({
    id, scenario_id: SCENARIO_ID, test_case_ref_id: `US01-${id.slice(-2)}`, title, preconditions: [],
    steps: ['Open the login page', 'Log in'], expected_result: 'The dashboard opens', priority: 'high',
    status: 'pending', confidence: 0.9, evaluation_status: approved ? 'approved' : 'needs_review',
    reviewer: approved ? 'Priya Reviewer' : null, approved_at: approved ? APPROVED_AT : null,
    evaluation_reason: null, playwright_script: null, script_validation_status: 'unverified',
    script_validation_attempts: 0, generated_at: now, test_data_sets: [], latest_script_heal: null,
  });
  const cases = [testCase(WAITING_ID, 'Waiting case', false), testCase(APPROVED_ID, 'Approved case', true)];

  const list = (path: string, body: () => unknown) => page.route(new RegExp(`/api/v1/projects/[^/]+/${path}$`), (route) => (
    route.request().method() === 'GET' ? route.fulfill({ json: body() }) : route.continue()
  ));
  await list('scenarios', () => [scenario]);
  await list('testcases', () => cases);
  await page.route(new RegExp(`/testcases/${WAITING_ID}$`), async (route) => {
    expect(route.request().postDataJSON()).toEqual({ evaluation_status: 'approved' });
    cases[0] = testCase(WAITING_ID, 'Waiting case', true);
    await route.fulfill({ json: cases[0] });
  });
}

async function openView(page: Page, session: Session, projectId: string, view: string) {
  await page.addInitScript(({ session, projectId }) => {
    sessionStorage.setItem('access_token', session.access_token);
    sessionStorage.setItem('refresh_token', session.refresh_token);
    sessionStorage.setItem('user', JSON.stringify(session.user));
    localStorage.setItem('active_project_id', projectId);
  }, { session, projectId });
  await page.goto(`${BASE_URL}/`);
  await page.waitForFunction(
    () => (window as Window & { appInstance?: { startingUp?: boolean } }).appInstance?.startingUp === false,
    undefined, { timeout: 60_000 },
  );
  await page.evaluate((hash) => { window.location.hash = hash; }, `#/${view}`);
  const panel = page.locator(`#${view}-view`);
  await expect(panel).toHaveClass(/\bactive\b/, { timeout: 60_000 });
  return panel;
}

test.describe('Approval enforcement (spec 0015)', () => {
  test('a tester sees who approved, but cannot approve or reject (AC-6, AC-7)', async ({ page, request }) => {
    const { projectId, requirementId, tester } = await createProject(request);
    await serveTestCases(page, requirementId);
    const view = await openView(page, tester, projectId, 'testcases');

    const approvedRow = view.getByRole('row', { name: /Approved case/ }).first();
    await expect(approvedRow).toContainText('by Priya Reviewer on ', { timeout: 30_000 });

    await view.getByRole('row', { name: /Waiting case/ }).first().click();
    await expect(view.getByRole('button', { name: 'Edit', exact: true })).toBeVisible();
    await expect(view.getByRole('button', { name: 'Approve', exact: true })).toHaveCount(0);
    await expect(view.getByRole('button', { name: 'Reject', exact: true })).toHaveCount(0);
    await expect(view.getByRole('button', { name: 'Bulk Approve' })).toHaveCount(0);
    await expect(view.getByRole('button', { name: 'Bulk Reject' })).toHaveCount(0);

    await view.getByRole('button', { name: 'Edit', exact: true }).click();
    const status = page.locator(`#testcases-view #tc-eval-status-in-${WAITING_ID}`);
    await expect(status).toBeVisible();
    for (const [value, display] of [['approved', 'none'], ['rejected', 'none'], ['needs_review', 'block']]) {
      await expect(status.locator(`option[value="${value}"]`)).toHaveCSS('display', display);
    }
  });

  test('a project manager approves, and the approver is shown (AC-6, AC-7)', async ({ page, request }) => {
    const { projectId, requirementId, manager } = await createProject(request);
    await serveTestCases(page, requirementId);
    const view = await openView(page, manager, projectId, 'testcases');

    const row = view.getByRole('row', { name: /Waiting case/ }).first();
    await expect(row).toContainText('Review Pending', { timeout: 30_000 });
    await row.click();
    await view.getByRole('button', { name: 'Approve', exact: true }).click();

    await expect(row).toContainText('by Priya Reviewer on ');
  });

  test('a batch with an unapproved case stops before any script is generated (AC-2)', async ({ page, request }) => {
    const { projectId, requirementId, manager } = await createProject(request);
    await serveTestCases(page, requirementId);
    const started: string[] = [];
    page.on('request', (r) => { if (/generate-script|batches\/execute/.test(r.url())) started.push(r.url()); });
    const view = await openView(page, manager, projectId, 'testcases');

    for (const id of [WAITING_ID, APPROVED_ID]) {
      await view.locator(`.tc-checkbox[data-id="${id}"]`).check({ timeout: 30_000 });
    }
    for (const button of ['Run Selected on Backend', 'Run Selected Batch']) {
      const [dialog] = await Promise.all([
        page.waitForEvent('dialog').then(async (d) => { const text = d.message(); await d.accept(); return text; }),
        view.getByRole('button', { name: button }).click(),
      ]);
      expect(dialog).toContain('must be approved before they can run');
      expect(dialog).toContain('Waiting case');
      expect(dialog).not.toContain('- Approved case');
    }
    expect(started).toEqual([]);
  });

  test('the test data run says its cases wait for review (AC-10)', async ({ page, request }) => {
    const { projectId, requirementId, manager } = await createProject(request);
    await serveTestCases(page, requirementId);
    const ids = Array.from({ length: 20 }, (_, i) => `case-${i}`);
    await page.route(/generate-testdata-tests/, (route) => route.fulfill({ json: {
      test_case_ids: ids, needs_review_ids: ids,
      test_data_report: {
        sample_dataset: { header: ['email'], rows: ids.map((id) => ({ email: `${id}@example.com` })), csv_text: 'email' },
        coverage_summary: {},
      },
    } }));
    const view = await openView(page, manager, projectId, 'testdatagent');

    await view.getByLabel('Select Requirement').selectOption(requirementId);
    await view.getByRole('button', { name: 'Run TestDataAgent' }).click();

    await expect(view.getByText('20 test cases saved, 20 waiting for review.')).toBeVisible({ timeout: 30_000 });
    await view.getByRole('link', { name: 'Review them in Test Cases' }).click();
    await expect(page.locator('#testcases-view')).toHaveClass(/\bactive\b/);
  });
});
