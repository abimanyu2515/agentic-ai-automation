import { test, expect, type Page } from '@playwright/test';

// The Self healing card of a run started with self healing (spec 0011, AC-11, amendment
// 2026-12-08): the `Passed after heal` headline and one row per locator heal. Every API
// call is mocked, so the test needs the served frontend only and saves nothing:
//   uvicorn backend.main:app --port 8000
//   npx playwright test e2e/healing-card.spec.ts --project=chromium
const BASE_URL = process.env.OBJREPO_BASE_URL || 'http://127.0.0.1:8000';
const PROJECT_ID = 'a0000000-0000-4000-8000-000000000031';
const TEST_CASE_ID = 'd0000000-0000-4000-8000-000000000031';
const EXECUTION_ID = 'e0000000-0000-4000-8000-000000000031';
const NOW = '2026-12-08T09:00:00+00:00';

const HEALED_LOCATOR = {
  heal_id: 'f0000000-0000-4000-8000-000000000031', key: 'login_page.login_button', status: 'applied', verified: 'passed',
  method: 'deterministic', confidence: 0.874,
  old_main_locator: "getByRole('button', { name: 'Login' })", new_main_locator: "getByRole('button', { name: 'Log in' })",
};
// No confidence, no method, no old locator: those parts are left out, never shown as 0% or "old →".
const BARE_LOCATOR = {
  heal_id: 'f0000000-0000-4000-8000-000000000032', key: 'login_page.<b>email</b>', status: 'suggested', verified: null,
  method: '', confidence: null, old_main_locator: null, new_main_locator: "getByLabel('Email')",
};

function savedRun(overrides: Record<string, unknown>) {
  return {
    id: EXECUTION_ID, test_case_id: TEST_CASE_ID, test_case_title: 'Login works', status: 'completed', stage: 'completed',
    outcome: 'healed', message: 'Healed 1 locator; the rerun passed.', locator_heals: [HEALED_LOCATOR], script_heals: [],
    test_status: 'passed', started_at: NOW, updated_at: NOW, finished_at: NOW, ...overrides,
  };
}

async function openApp(page: Page, healingRun: Record<string, unknown>, stream: Record<string, unknown>[] = []) {
  const user = { id: PROJECT_ID, email: 'qa@example.test', full_name: 'QA', role: 'Project Manager', permissions: ['Executions.create', 'TestCases.edit'] };
  const project = { id: PROJECT_ID, name: 'Healing', description: '', framework: 'playwright', target_url: 'https://heal.example.test', is_safe_test_environment: true, self_healing_enabled: true, created_at: NOW };
  await page.route('**/api/v1/**', (route) => {
    const path = new URL(route.request().url()).pathname.replace('/api/v1', '');
    if (path === '/auth/me') return route.fulfill({ json: user });
    if (path === '/projects') return route.fulfill({ json: [project] });
    if (path === `/projects/${PROJECT_ID}`) return route.fulfill({ json: project });
    if (path === `/projects/${PROJECT_ID}/healing-runs/${EXECUTION_ID}`) return route.fulfill({ json: healingRun });
    // An ended run with no execution result renders the card alone.
    if (path === `/projects/${PROJECT_ID}/executions/${EXECUTION_ID}`) return route.fulfill({ status: 404, json: { detail: 'Not found' } });
    if (path.endsWith('/execution-stream')) {
      return route.fulfill({ contentType: 'text/event-stream', body: stream.map((event) => `data: ${JSON.stringify(event)}\n\n`).join('') });
    }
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
  await page.evaluate((id) => { window.location.hash = `#/execution/${id}`; }, EXECUTION_ID);
  const card = page.locator('#obs-heal-indicator');
  await expect(card).toBeVisible();
  return card;
}

test('a saved healed run shows Passed after heal and each heal with its locators, confidence, and method', async ({ page }) => {
  const card = await openApp(page, savedRun({ locator_heals: [HEALED_LOCATOR, BARE_LOCATOR] }));

  await expect(card.locator('#heal-card-headline')).toBeVisible();
  await expect(card.locator('#heal-card-headline')).toHaveText('Passed after heal');
  const rows = card.locator('#obs-heal-changes li');
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0)).toHaveText(
    "Locator login_page.login_button getByRole('button', { name: 'Login' }) → getByRole('button', { name: 'Log in' }) · 87% · Matching rules · kept, the rerun passed",
  );
  await expect(rows.nth(0).locator('code')).toHaveCount(3);
  // Missing parts are left out, and page text stays text.
  await expect(rows.nth(1)).toHaveText("Locator login_page.<b>email</b> getByLabel('Email') · saved as a suggestion for review");
  await expect(rows.nth(1)).not.toContainText('%');
  await expect(rows.nth(1)).not.toContainText('→');
});

for (const [name, overrides] of [
  ['a reverted run', { outcome: 'reverted', test_status: 'failed', locator_heals: [{ ...HEALED_LOCATOR, verified: 'failed' }] }],
  ['a healed run whose test did not pass', { outcome: 'healed', test_status: 'failed' }],
] as const) {
  test(`${name} shows no Passed after heal headline`, async ({ page }) => {
    const card = await openApp(page, savedRun(overrides));
    await expect(card.locator('#obs-heal-changes li')).toHaveCount(1);
    await expect(card.locator('#heal-card-headline')).toBeHidden();
  });
}

test('the live card shows Passed after heal when the stream reports a healed outcome', async ({ page }) => {
  const healing = { outcome: 'healed', message: 'Healed 1 locator; the rerun passed.', locator_heals: [HEALED_LOCATOR], script_heals: [] };
  const card = await openApp(page, savedRun({ status: 'running', stage: 'rerun', outcome: null, test_status: null, finished_at: null }), [
    { status: 'Running', timeline: 'Running', log: 'npx playwright test' },
    { status: 'Self Healing', timeline: 'Healing locators', log: 'Applied heal', healing },
  ]);
  await expect(card.locator('#heal-card-headline')).toBeVisible();
  await expect(card.locator('#obs-heal-changes li').first()).toContainText('87% · Matching rules · kept, the rerun passed');
});
