import { type Page, expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

// The TestDataAgent page (spec 0014, AC-10, AC-11, AC-16, AC-21). Needs only the app.
// Every answer of FastAPI is made up here, because the data comes from an LLM.
const PROJECT = '33333333-3333-4333-8333-333333333333';
const EVERYTHING = ['TestCases.view', 'TestCases.create', 'Requirements.view', 'Scenarios.view'];

const requirement = (id: string, title: string) => ({
  id, title, requirement_id: id.toUpperCase(), requirement_title: title, description: `${title} works`, uploaded_at: '2026-12-01T10:00:00Z',
  priority: 'high', business_domain: 'general', jira_issue_key: null, jira_issue_url: null, release_id: 'r1',
});
const rows = Array.from({ length: 20 }, (_, index) => ({
  email: index === 0 ? '<img src=x onerror=alert(1)>' : `user${index}@example.com`, expected: index < 12 ? 'accepted' : 'refused',
}));

async function fakeBackend(page: Page, permissions = EVERYTHING) {
  const asked: string[] = [];
  let release = () => {};
  const answered = new Promise<void>((resolve) => { release = resolve; });

  await page.context().addCookies([{ name: 'agentic_access', value: 'made-up', url: 'http://localhost' }]);
  await page.route('**/api/backend-status', (route) => route.fulfill({ json: { reachable: true } }));
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname.replace('/api/v1', '');
    if (path === '/auth/me') return route.fulfill({ json: { id: 'u1', email: 'a@b.c', full_name: 'Ada Tester', role: 'Tester', permissions } });
    if (path === '/auth/authorize') return route.fulfill({ json: { project_id: PROJECT } });
    const project = {
      id: PROJECT, name: 'Shop', description: '', line_of_business: 'general', framework: 'playwright', created_at: '2026-12-01T10:00:00Z',
      target_url: null, is_safe_test_environment: false,
    };
    if (path === '/projects') return route.fulfill({ json: [project] });
    if (path === `/projects/${PROJECT}`) return route.fulfill({ json: project });
    if (path.endsWith('/releases')) return route.fulfill({ json: [{ id: 'r1', name: 'Release 1', description: null, status: 'Active' }] });
    if (path.endsWith('/cycles')) return route.fulfill({ json: [] });
    if (path.endsWith('/requirements')) return route.fulfill({ json: [requirement('req-1', 'Login'), requirement('req-2', 'Checkout')] });
    if (path.endsWith('/scenarios') || path.endsWith('/testcases')) return route.fulfill({ json: [] });
    if (path.includes('/agent-activity/')) return route.fulfill({ json: { steps: [] } });
    if (path === '/playwright/workspace') {
      const ids = (url.searchParams.get('test_case_ids') ?? '').split(',').filter(Boolean);
      return route.fulfill({ json: { test_cases: ids.map((id) => ({ id, title: `Case ${id}`, playwright_script: 'await page.goto("about:blank");', is_frozen: false })) } });
    }
    if (path.endsWith('/generate-testdata-tests') && request.method() === 'POST') {
      asked.push(`${path}${url.search}`);
      await answered;
      return route.fulfill({
        json: {
          test_case_ids: Array.from({ length: 20 }, (_, index) => `tc-${index}`),
          test_data_report: {
            sample_dataset: { header: ['email', 'expected'], rows, csv_text: 'email,expected\n' },
            coverage_summary: { positive_cases: 12, negative_cases: 6, boundary_cases: 2 },
            context_understood: { assumptions_and_questions: ['Emails are unique.'] },
          },
        },
      });
    }
    return route.fulfill({ status: 404, json: { detail: `No fake for ${path}` } });
  });
  return { asked, release };
}

test('a run goes on when you leave the page, and its rows show as text when you come back', async ({ page }) => {
  const backend = await fakeBackend(page);
  let alerted = false;
  page.on('dialog', (dialog) => { alerted = true; void dialog.dismiss(); });

  await page.goto(`/projects/${PROJECT}/test-data?requirement=req-1`);
  // Without Executions.create there is nothing to run.
  await expect(page.getByRole('button', { name: 'Generate test data and run' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Run TestDataAgent' }).click();
  await expect(page.getByRole('button', { name: 'Generating test data and cases' })).toBeDisabled();
  expect(backend.asked).toEqual([`/projects/${PROJECT}/requirements/req-1/generate-testdata-tests?generate_scripts=false`]);

  await page.getByRole('link', { name: 'Open test cases' }).click();
  await expect(page).toHaveURL(/\/test-cases\?requirement=req-1$/);
  backend.release();
  await page.goBack();

  await expect(page.getByRole('heading', { name: 'Generated and saved 20 test data rows and approved test cases' })).toBeVisible();
  await expect(page.getByText('Positive 12')).toBeVisible();
  await expect(page.getByText('Boundary 2')).toBeVisible();
  await expect(page.getByText('Emails are unique.')).toBeVisible();
  const table = page.getByRole('region', { name: 'Generated test data' });
  await expect(table.getByRole('row')).toHaveCount(21);
  await expect(table.getByRole('cell', { name: '<img src=x onerror=alert(1)>' })).toBeVisible();
  expect(alerted).toBe(false);
  expect(backend.asked).toHaveLength(1);

  // Another requirement has no run of its own.
  await page.goto(`/projects/${PROJECT}/test-data?requirement=req-2`);
  await expect(page.getByRole('button', { name: 'Run TestDataAgent' })).toBeEnabled();
  await expect(page.getByRole('region', { name: 'Generated test data' })).toHaveCount(0);

  const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
  expect(violations).toEqual([]);
});

test('a role that cannot create test cases sees no run button', async ({ page }) => {
  await fakeBackend(page, ['TestCases.view', 'Requirements.view']);
  await page.goto(`/projects/${PROJECT}/test-data`);
  await expect(page.getByRole('heading', { name: 'TestDataAgent' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Run TestDataAgent' })).toHaveCount(0);
});

test('generate and run opens the workspace, which asks once and never runs by itself', async ({ page }) => {
  const backend = await fakeBackend(page, [...EVERYTHING, 'Executions.create', 'Playwright.view', 'TestCases.edit']);
  backend.release();
  const starts: string[] = [];
  page.on('request', (request) => request.url().endsWith('/api/execute') && starts.push(request.url()));
  await page.route('**/api/status?*', (route) => route.fulfill({ json: { executions: [], queue: [], current: null, workspaceIds: [] } }));

  await page.goto(`/projects/${PROJECT}/test-data?requirement=req-1`);
  await page.getByRole('button', { name: 'Generate test data and run' }).click();
  await expect(page).toHaveURL(/\/workspace\?test_case_ids=tc-0%2Ctc-1/);
  // One call writes the data, the test cases, and their scripts.
  expect(backend.asked).toEqual([`/projects/${PROJECT}/requirements/req-1/generate-testdata-tests`]);

  const question = page.getByRole('alertdialog');
  await expect(question).toContainText('Run these test cases?');
  await expect(question).toContainText('20 test cases');
  await question.getByRole('button', { name: 'Cancel' }).click();
  await expect(page.getByText('Batch queue, 20 test cases')).toBeVisible();

  // The offer lived in memory: a reload, or the same link, does not ask again.
  await page.reload();
  await expect(page.getByText('Batch queue, 20 test cases')).toBeVisible();
  await expect(question).toBeHidden();
  expect(starts).toEqual([]);

  const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
  expect(violations).toEqual([]);
});
