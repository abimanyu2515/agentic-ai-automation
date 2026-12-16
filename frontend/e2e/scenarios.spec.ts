import { type Page, expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

// Scenarios and their review queue (spec 0014, AC-10, AC-11, AC-13, AC-16, AC-21).
// Needs only the app. Every answer of FastAPI is made up here, because scenarios
// come from an LLM and no test may change real data.
const PROJECT = '11111111-1111-4111-8111-111111111111';
const EVERYTHING = ['Scenarios.view', 'Scenarios.create', 'Scenarios.edit', 'Scenarios.approve', 'Scenarios.delete', 'Requirements.view', 'Requirements.edit'];

const requirement = (id: string, title: string, release_id = 'r1') => ({
  id, title, requirement_id: id.toUpperCase(), requirement_title: title, description: `${title} works`, uploaded_at: '2026-12-01T10:00:00Z',
  priority: 'high', business_domain: 'general', jira_issue_key: null, jira_issue_url: null, release_id,
});
const scenario = (id: string, requirement_id: string, change = {}) => ({
  id, requirement_id, scenario_ref_id: id.toUpperCase(), scenario_name: `Scenario ${id}`, description: `Steps of ${id}`, priority: 'medium',
  path_type: 'happy_path', confidence: 0.9, approved: false, rejected: false, reviewer: null, approved_at: null,
  jira_issue_key: null, jira_issue_url: null, jira_sync_status: null, ...change,
});

interface Fake {
  permissions?: string[];
  /** These scenarios cannot be saved. */
  broken?: string[];
}

async function fakeBackend(page: Page, { permissions = EVERYTHING, broken = [] }: Fake = {}) {
  let scenarios = [
    scenario('s1', 'req-1'),
    scenario('s2', 'req-1', { path_type: 'negative' }),
    scenario('s3', 'req-1', { approved: true, reviewer: 'System', approved_at: '2026-12-02T10:00:00Z' }),
    scenario('s4', 'req-2'),
    scenario('s5', 'req-2', { rejected: true }),
  ];
  scenarios = scenarios.map((item, index) => ({ ...item, scenario_ref_id: `US0${index + 1}` }));
  const notes = ['[2026-12-05 09:30 AM] <img src=x onerror=alert(1)>'];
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

    if (path === '/auth/me') return route.fulfill({ json: { id: 'u1', email: 'a@b.c', full_name: 'Ada Reviewer', role: 'Tester', permissions } });
    if (path === '/auth/authorize') return route.fulfill({ json: { project_id: PROJECT } });
    if (path === '/auth/refresh') return route.fulfill({ json: {} });
    const project = { id: PROJECT, name: 'Shop', description: '', line_of_business: 'general', framework: 'playwright', created_at: '2026-12-01T10:00:00Z', target_url: null };
    if (path === '/projects') return route.fulfill({ json: [project] });
    if (path === `/projects/${PROJECT}`) return route.fulfill({ json: project });
    if (path.endsWith('/releases')) {
      return route.fulfill({ json: [{ id: 'r1', name: 'Release 1' }, { id: 'r2', name: 'Release 2' }].map((item) => ({ ...item, description: null, status: 'Active' })) });
    }
    if (path.endsWith('/cycles')) return route.fulfill({ json: [] });
    if (path.endsWith('/requirements')) {
      return route.fulfill({ json: [requirement('req-1', 'Login'), requirement('req-2', 'Checkout'), requirement('req-3', 'Refund', 'r2')] });
    }
    if (path.includes('/agent-activity/')) return route.fulfill({ json: { steps: [] } });
    if (path.endsWith('/generate-scenarios')) {
      await generated;
      const added = scenario('s9', 'req-1', { scenario_name: 'A new scenario' });
      scenarios = body.mode === 'replace' ? [...scenarios.filter((item) => item.requirement_id !== 'req-1'), added] : [...scenarios, added];
      return route.fulfill({ json: [added] });
    }
    if (path.endsWith('/notes')) {
      if (method === 'GET') return route.fulfill({ json: notes });
      notes.push(`[2026-12-05 10:00 AM] ${body.note}`);
      return route.fulfill({ json: { status: 'success' } });
    }
    if (path.endsWith('/scenarios')) return route.fulfill({ json: scenarios });
    if (method === 'PUT' && path.includes('/scenarios/')) {
      if (broken.includes(id)) return route.fulfill({ status: 403, json: { detail: 'Not your scenario' } });
      scenarios = scenarios.map((item) => (item.id === id ? { ...item, ...body, rejected: Boolean(body.rejected) } : item));
      return route.fulfill({ json: scenarios.find((item) => item.id === id) });
    }
    if (method === 'DELETE' && path.includes('/scenarios/')) {
      scenarios = scenarios.filter((item) => item.id !== id);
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

test('the page shows the scenarios of one requirement, and the address holds it', async ({ page }) => {
  await fakeBackend(page);
  await page.goto(at('scenarios'));
  await expect(row(page, 'Scenario s1')).toContainText('Positive');
  await expect(row(page, 'Scenario s2')).toContainText('Negative');
  await expect(row(page, 'Scenario s3')).toContainText('by System');
  await expect(row(page, 'Scenario s4')).toHaveCount(0);

  await page.getByRole('combobox', { name: /^Requirement:/ }).click();
  await page.getByPlaceholder('Search title, ID, or description').fill('req-2');
  await page.getByRole('option', { name: 'REQ-2: Checkout' }).click();
  await expect(page).toHaveURL(/requirement=req-2$/);
  await expect(row(page, 'Scenario s5')).toContainText('Rejected');
  await page.reload();
  await expect(row(page, 'Scenario s4')).toBeVisible();

  // A link to a requirement of another release works, and choosing a release leaves it.
  await page.goto(`${at('scenarios')}?requirement=req-3`);
  await expect(page.getByRole('combobox', { name: 'Requirement: REQ-3: Refund' })).toBeVisible();
  await page.getByRole('combobox', { name: 'Release' }).click();
  await page.getByRole('option', { name: 'Release 2' }).click();
  await expect(page).toHaveURL(new RegExp(`${at('scenarios')}$`));
});

test('the queue lists what waits in every requirement, and keeps what could not be saved', async ({ page }) => {
  const { writes } = await fakeBackend(page, { broken: ['s2'] });
  await page.goto(at('scenarios/review'));
  for (const name of ['s1', 's2', 's4']) await expect(row(page, `Scenario ${name}`)).toBeVisible();
  for (const name of ['s3', 's5']) await expect(row(page, `Scenario ${name}`)).toHaveCount(0);

  await page.getByRole('checkbox', { name: 'Select all scenarios' }).click();
  await page.getByRole('button', { name: 'Approve selected' }).click();
  await expect(page.getByText('1 of 3 could not be approved. Not your scenario')).toBeVisible();
  await expect(row(page, 'Scenario s1')).toHaveCount(0);
  await expect(row(page, 'Scenario s4')).toHaveCount(0);
  await expect(row(page, 'Scenario s2')).toContainText('Not saved: Not your scenario');
  await expect(page.getByRole('checkbox', { name: 'Select Scenario s2' })).toBeChecked();
  expect(writes.map(({ path, body }) => [path.split('/').at(-1), body])).toEqual(['s1', 's2', 's4'].map((id) => [id, { approved: true }]));
});

test('one item is rejected from its row, and the filter narrows the queue', async ({ page }) => {
  const { writes } = await fakeBackend(page);
  await page.goto(`${at('scenarios/review')}?requirement=req-2`);
  await expect(row(page, 'Scenario s1')).toHaveCount(0);
  await page.getByRole('button', { name: 'Reject Scenario s4' }).click();
  await expect(page.getByText('Nothing waits for a decision')).toBeVisible();
  expect(writes[0].body).toEqual({ approved: false, rejected: true });
  await page.getByRole('button', { name: 'Show all requirements' }).click();
  await expect(row(page, 'Scenario s1')).toBeVisible();
});

test('rejecting an approved scenario and replacing scenarios both ask first', async ({ page }) => {
  const { writes, finishGenerating } = await fakeBackend(page);
  await page.goto(at('scenarios'));
  await page.getByRole('checkbox', { name: 'Select Scenario s3' }).click();
  await page.getByRole('button', { name: 'Reject selected' }).click();
  await expect(page.getByRole('alertdialog')).toContainText('deletes the test cases');
  await page.getByRole('button', { name: 'Cancel' }).click();
  expect(writes).toEqual([]);

  await page.getByLabel('Maximum', { exact: true }).fill('51');
  await expect(page.getByRole('button', { name: 'Generate Scenarios' })).toBeDisabled();
  // Empty means the requirement decides.
  await page.getByLabel('Maximum', { exact: true }).fill('');
  await page.getByRole('button', { name: 'Generate Scenarios' }).click();
  await expect(page.getByRole('alertdialog')).toContainText('has 3 scenarios');
  await page.getByRole('button', { name: 'Add', exact: true }).click();

  // Leaving the page does not stop it, and coming back shows that it runs (AC-16).
  await expect(page.getByRole('button', { name: 'Generating' })).toBeDisabled();
  await page.getByRole('link', { name: 'Requirement', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Requirements', level: 1 })).toBeVisible();
  await page.getByRole('link', { name: 'Scenarios', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Generating' })).toBeDisabled();
  finishGenerating();
  await expect(row(page, 'A new scenario')).toBeVisible();
  expect(writes).toEqual([{ method: 'POST', path: expect.stringContaining('req-1/generate-scenarios'), body: { mode: 'append' } }]);
});

test('a row opens to its steps, comments, and actions', async ({ page }) => {
  const { writes } = await fakeBackend(page);
  await page.goto(at('scenarios'));
  await page.getByRole('button', { name: 'Scenario s1', exact: true }).press('Enter');
  await expect(page.getByText('Steps of s1')).toBeVisible();
  // Text of users is text.
  await expect(page.getByText('<img src=x onerror=alert(1)>')).toBeVisible();
  await page.getByLabel('Review comment').fill('Looks right');
  await page.getByRole('button', { name: 'Add comment' }).click();
  await expect(page.getByRole('listitem').filter({ hasText: 'Looks right' })).toBeVisible();

  await page.getByRole('button', { name: 'Edit', exact: true }).click();
  await page.getByLabel('Name', { exact: true }).fill('');
  await page.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByText('Enter a name.')).toBeVisible();
  await page.getByLabel('Name', { exact: true }).fill('Renamed');
  await page.getByRole('button', { name: 'Save' }).click();
  await expect(row(page, 'Renamed')).toBeVisible();

  await page.getByRole('button', { name: 'Delete', exact: true }).click();
  await page.getByRole('alertdialog').getByRole('button', { name: 'Delete' }).click();
  await expect(row(page, 'Renamed')).toHaveCount(0);
  expect(writes.map(({ method }) => method)).toEqual(['POST', 'PUT', 'DELETE']);
});

test('a role that may only look sees no action', async ({ page }) => {
  await fakeBackend(page, { permissions: ['Scenarios.view'] });
  await page.goto(at('scenarios'));
  await page.getByRole('button', { name: 'Scenario s1', exact: true }).click();
  await expect(page.getByText('Steps of s1')).toBeVisible();
  const main = page.getByRole('main');
  for (const name of [/Generate/, /Approve/, /Reject/, 'Edit', 'Duplicate', 'Delete', 'Add comment']) {
    await expect(main.getByRole('button', { name })).toHaveCount(0);
  }
  await expect(main.getByRole('checkbox')).toHaveCount(0);
});

for (const theme of ['dark', 'light'] as const) {
  test(`both pages are accessible at 1024 px in the ${theme} theme`, async ({ page }) => {
    await page.setViewportSize({ width: 1024, height: 800 });
    await page.addInitScript((value) => localStorage.setItem('theme', value), theme);
    await fakeBackend(page);
    for (const view of ['scenarios', 'scenarios/review']) {
      await page.goto(at(view));
      await page.getByRole('button', { name: 'Scenario s1', exact: true }).click();
      await expect(page.getByText('Steps of s1')).toBeVisible();
      await expect(page.getByLabel('Review comment')).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
      expect(await page.locator('[data-slot=table-container]').evaluate((box) => box.scrollWidth - box.clientWidth)).toBeLessThanOrEqual(0);
      const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
      expect(violations.map(({ id, nodes }) => [id, nodes.map(({ html }) => html)])).toEqual([]);
      await page.screenshot({ path: test.info().outputPath(`${view.replace('/', '-')}.png`), fullPage: true });
    }
  });
}
