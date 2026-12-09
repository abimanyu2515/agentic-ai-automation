import { test, expect, type APIRequestContext, type Page, type Route } from '@playwright/test';

// Browser tests for spec 0024: a failed run's analysis lands in the background.
// Needs the backend running with the seeded development users, for example:
//   uvicorn backend.main:app --port 8000
//   ANALYSIS_BASE_URL=http://127.0.0.1:8000 npx playwright test e2e/failure-analysis.spec.ts --project=chromium
//
// The page, sign in and project are real. The execution list and detail routes
// are stubbed with page.route: the run answers `pending` until the test calls
// `finish()`, standing in for a slow LLM. No run, LLM, or Jira is needed.
const BASE_URL = process.env.ANALYSIS_BASE_URL || process.env.BUGS_BASE_URL || 'http://127.0.0.1:8000';
const EXECUTION_ID = '44444444-4444-4444-8444-444444444444';
const ROOT_CAUSE = 'The checkout API returned 500 after the coupon was applied.';

test.setTimeout(240_000);

type Session = { access_token: string; refresh_token: string; user: unknown };

async function signIn(request: APIRequestContext): Promise<Session> {
  const login = await request.post(`${BASE_URL}/api/v1/auth/login`, {
    data: { email: 'pm@agenticai.com', password: 'pmpassword' },
  });
  expect(login.ok()).toBeTruthy();
  return login.json();
}

async function createProject(request: APIRequestContext, session: Session): Promise<string> {
  const suffix = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
  const created = await request.post(`${BASE_URL}/api/v1/projects`, {
    headers: { Authorization: `Bearer ${session.access_token}` },
    data: {
      name: `Failure analysis e2e ${suffix}`,
      description: 'Created by the failure analysis browser test',
      framework: 'playwright',
      target_url: `https://analysis-${suffix}.example.test`,
    },
  });
  expect(created.ok()).toBeTruthy();
  return (await created.json()).id;
}

function failedRun(done: boolean) {
  return {
    id: EXECUTION_ID,
    test_case_id: '55555555-5555-4555-8555-555555555555',
    status: 'failed',
    duration_seconds: 12.5,
    error_message: 'expect(page).toHaveURL failed',
    executed_at: new Date().toISOString(),
    batch_id: null,
    test_cycle_id: null,
    ai_provenance: {},
    failure_category: done ? 'Product Bug' : null,
    root_cause_summary: done ? ROOT_CAUSE : null,
    confidence: done ? 0.9 : null,
    analysis_status: done ? 'done' : 'pending',
    analyzed_at: done ? new Date().toISOString() : null,
  };
}

// The run stays `pending` until `finish()` is called, then reads as `done`.
// App startup reads the list too, so a read count would be unreliable.
async function stubExecutions(page: Page, projectId: string) {
  let done = false;
  const base = `/api/v1/projects/${projectId}/executions`;
  await page.route(url => url.pathname === base || url.pathname === `${base}/${EXECUTION_ID}`, async (route: Route) => {
    if (route.request().method() !== 'GET') return route.continue();
    const run = failedRun(done);
    const path = new URL(route.request().url()).pathname;
    return route.fulfill({ json: path === base ? [run] : { execution: run, logs: [], report: {} } });
  });
  return { finish: () => { done = true; } };
}

async function openApp(page: Page, session: Session, projectId: string, hash: string, ready: (page: Page) => Promise<void>) {
  await page.addInitScript(({ session, projectId }) => {
    sessionStorage.setItem('access_token', session.access_token);
    sessionStorage.setItem('refresh_token', session.refresh_token);
    sessionStorage.setItem('user', JSON.stringify(session.user));
    localStorage.setItem('active_project_id', projectId);
  }, { session, projectId });
  await page.goto(`${BASE_URL}/`);
  // Startup restores the saved project and then routes to the dashboard, so
  // keep asking for the view until it sticks.
  await expect(async () => {
    await page.evaluate(target => {
      if (window.location.hash !== target) window.location.hash = target;
    }, hash);
    await ready(page);
  }).toPass({ timeout: 150_000 });
}

test.describe('Failure analysis in the background', () => {
  test.describe.configure({ mode: 'serial' });

  test('execution details shows the badge, then the analysis without a reload', async ({ page, request }) => {
    // covers: AC-13
    const session = await signIn(request);
    const projectId = await createProject(request, session);
    const analysis = await stubExecutions(page, projectId);

    await openApp(page, session, projectId, `#/execution/${EXECUTION_ID}`, async p => {
      await expect(p.locator('#analysis-running-badge')).toBeVisible({ timeout: 1000 });
    });
    await expect(page.locator('#analysis-running-badge')).toHaveText('Analysis running');
    await expect(page.locator('#analysis-running-badge')).toHaveAttribute('role', 'status');
    analysis.finish();

    // The poll runs every 5 seconds and picks up the finished analysis.
    await expect(page.getByText(ROOT_CAUSE)).toBeVisible({ timeout: 30_000 });
    await expect(page.locator('#execution-observer-body')).toContainText('Product Bug');
    await expect(page.locator('#analysis-running-badge')).toHaveCount(0);
  });

  test('history shows Analysing, then the category in place', async ({ page, request }) => {
    // covers: AC-14
    const session = await signIn(request);
    const projectId = await createProject(request, session);
    const analysis = await stubExecutions(page, projectId);

    const cell = page.locator(`td[data-analysis-cell="${EXECUTION_ID}"]`);
    await openApp(page, session, projectId, '#/executions', async () => {
      await expect(cell).toContainText('Analysing', { timeout: 1000 });
    });

    analysis.finish();
    await expect(cell).toContainText('Product Bug', { timeout: 30_000 });
    await expect(cell.locator('.analysis-tag')).toHaveCount(0);
  });
});
