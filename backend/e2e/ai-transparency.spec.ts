import { test, expect, type APIRequestContext, type Page } from '@playwright/test';

// Browser tests for AI transparency (spec 0017, AC-1, AC-4, AC-5).
// Needs the backend running with the seeded development users, for example:
//   uvicorn backend.main:app --port 8000
//   OBJREPO_BASE_URL=http://127.0.0.1:8000 npx playwright test e2e/ai-transparency.spec.ts --project=chromium
const BASE_URL = process.env.OBJREPO_BASE_URL || 'http://127.0.0.1:8000';
const API = `${BASE_URL}/api/v1`;

test.setTimeout(120_000);

type Session = { access_token: string; refresh_token: string; user: { id: string } };

async function signIn(request: APIRequestContext, email: string, password: string): Promise<Session> {
  const login = await request.post(`${API}/auth/login`, { data: { email, password } });
  expect(login.ok()).toBeTruthy();
  return login.json();
}

// A project the Project Manager opens. An admin always starts without a project.
async function createProject(request: APIRequestContext) {
  const admin = await signIn(request, 'admin@agenticai.com', 'admin123');
  const headers = { Authorization: `Bearer ${admin.access_token}` };
  const suffix = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
  const project = await request.post(`${API}/projects`, {
    headers,
    data: {
      name: `Transparency e2e ${suffix}`, description: 'Created by the AI transparency browser test',
      framework: 'playwright', target_url: `https://transparency-${suffix}.example.test`,
    },
  });
  expect(project.ok()).toBeTruthy();
  const projectId = (await project.json()).id;
  const requirement = await request.post(`${API}/projects/${projectId}/requirements`, {
    headers, data: { title: 'Refunds', description: 'Staff refund orders', priority: 'high', business_domain: 'orders' },
  });
  expect(requirement.ok()).toBeTruthy();
  const roles: { id: string; name: string }[] = await (await request.get(`${API}/admin/roles`, { headers })).json();
  const session = await signIn(request, 'pm@agenticai.com', 'pmpassword');
  const assigned = await request.post(`${API}/projects/${projectId}/users`, {
    headers, data: { user_id: session.user.id, role_id: roles.find((role) => role.name === 'Project Manager')!.id },
  });
  expect(assigned.ok()).toBeTruthy();
  return { projectId, requirementId: (await requirement.json()).id, session };
}

const SCENARIO_ID = 'c0000000-0000-4000-8000-000000000017';
const NEW_ID = 'd0000000-0000-4000-8000-000000000017';
const EDITED_ID = 'd0000000-0000-4000-8000-000000000018';
const OLD_ID = 'd0000000-0000-4000-8000-000000000019';
const PROVENANCE = {
  model: 'gpt-4o', role: 'generation', prompts: ['test_case_prompt@1a2b3c4d'], generated_at: '2026-12-05T09:30:00Z',
};

// Generating content needs an LLM, so the lists are served with stored provenance.
async function serveItems(page: Page, requirementId: string) {
  const now = new Date().toISOString();
  const scenario = {
    id: SCENARIO_ID, requirement_id: requirementId, scenario_ref_id: 'US01', scenario_name: 'Refund an order',
    description: 'Refund', priority: 'high', confidence: 0.9, approved: true, rejected: false,
    reviewer: 'Priya Reviewer', approved_at: now, generated_at: now, path_type: 'happy_path', tags: [],
    ai_provenance: { content: { ...PROVENANCE, prompts: ['scenario_prompt@5e6f7a8b'] } },
  };
  const testCase = (id: string, title: string, ai_provenance: object) => ({
    id, scenario_id: SCENARIO_ID, test_case_ref_id: `US01-${id.slice(-2)}`, title, preconditions: [],
    steps: ['Open the order', 'Click Refund'], expected_result: 'A PIN dialog opens', priority: 'high',
    status: 'pending', confidence: 0.9, evaluation_status: 'needs_review', reviewer: null, approved_at: null,
    evaluation_reason: null, playwright_script: 'test("x", async () => {});', script_validation_status: 'unverified',
    script_validation_attempts: 0, generated_at: now, test_data_sets: [], latest_script_heal: null, ai_provenance,
  });
  const cases = [
    testCase(NEW_ID, 'Fresh case', { steps: PROVENANCE, script: { ...PROVENANCE, model: 'gemini-2.5-pro' } }),
    testCase(EDITED_ID, 'Edited case', { steps: { ...PROVENANCE, edited_by: 'Sam Tester', edited_at: now } }),
    testCase(OLD_ID, 'Old case', {}),
  ];
  const list = (path: string, body: () => unknown) => page.route(new RegExp(`/api/v1/projects/[^/]+/${path}$`), (route) => (
    route.request().method() === 'GET' ? route.fulfill({ json: body() }) : route.continue()
  ));
  await list('scenarios', () => [scenario]);
  await list('testcases', () => cases);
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

test.describe('AI transparency (spec 0017)', () => {
  test('the chat says it is an AI and can be wrong (AC-1)', async ({ page, request }) => {
    const { projectId, session } = await createProject(request);
    await openView(page, session, projectId, 'dashboard');

    await page.getByRole('button', { name: 'Ask the AI assistant' }).click();
    const header = page.locator('.chat-header');
    await expect(header.locator('.chat-title-main')).toHaveText('AI Assistant');
    await expect(header.locator('.chat-subtitle')).toHaveText('AI can make mistakes. Check important results.');
    await expect(header.locator('.chat-subtitle')).toBeVisible();
  });

  test('test cases show who wrote them, with the model on hover (AC-4, AC-5)', async ({ page, request }) => {
    const { projectId, requirementId, session } = await createProject(request);
    await serveItems(page, requirementId);
    const view = await openView(page, session, projectId, 'testcases');

    const fresh = view.getByRole('row', { name: /Fresh case/ }).first();
    await expect(fresh.locator('.badge-ai').first()).toHaveText('AI', { timeout: 30_000 });
    await expect(fresh.locator('.badge-ai').first()).toHaveAttribute('title', /Model: gpt-4o \(generation\)/);
    await expect(fresh.locator('.badge-ai').first()).toHaveAttribute('title', /Prompt: test_case_prompt@1a2b3c4d/);
    await expect(fresh.getByText('AI script')).toHaveAttribute('title', /gemini-2\.5-pro/);

    const edited = view.getByRole('row', { name: /Edited case/ }).first();
    await expect(edited.locator('.badge-ai').first()).toHaveText('AI · edited by Sam Tester');

    const old = view.getByRole('row', { name: /Old case/ }).first();
    await expect(old.locator('.badge-ai')).toHaveCount(1);
    await expect(old.locator('.badge-ai')).toHaveAttribute('title', 'Written by AI. The model was not recorded.');
  });

  test('scenarios carry the AI label (AC-5)', async ({ page, request }) => {
    const { projectId, requirementId, session } = await createProject(request);
    await serveItems(page, requirementId);
    const view = await openView(page, session, projectId, 'scenarios');

    const row = view.getByRole('row', { name: /Refund an order/ }).first();
    await expect(row.locator('.badge-ai')).toHaveAttribute('title', /Prompt: scenario_prompt@5e6f7a8b/, { timeout: 30_000 });
  });
});
