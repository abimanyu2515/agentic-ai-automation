import { type Page, expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

// Both dashboards, and the accessibility and visual panels (spec 0014, task 10: AC-10, AC-11, AC-21).
// Needs only the app. FastAPI is made up here.
const PROJECT = '55555555-5555-4555-8555-555555555555';
const EVERYTHING = ['Dashboard.view', 'Executions.view', 'Executions.edit', 'Executions.create', 'Requirements.view', 'Scenarios.view', 'TestCases.view'];
const at = (view: string) => `/projects/${PROJECT}/${view}`;
// A 1 by 1 PNG for every image route.
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=', 'base64');

const metrics = (change = {}) => ({
  totalReqs: 3, totalScenarios: 6, totalTestCases: 8, totalExecutions: 5, passRatio: '60%', coveragePct: '75%',
  uiCount: 6, apiCount: 1, manualCount: 1, passedCount: 3, failedCount: 2, yetToExecuteCount: 3,
  approvedCount: 4, rejectedCount: 1, pendingCount: 1, trendLabels: ['Dec 06', 'Dec 07'], trendPassed: [2, 1], trendFailed: [1, 1],
  domainLabels: ['payments', 'general'], domainCountsData: [2, 1], priorityHighCount: 2, priorityMediumCount: 5, priorityLowCount: 1,
  defectOpenCount: 1, defectResolvedCount: 0, defectRetestCount: 1, defectClosedCount: 3,
  recentExecutions: [{ id: 'e1', test_case_id: 't1', tcName: 'Pay by card', tcCustomId: 'TC-001', status: 'passed', duration_seconds: 12.34, executed_at: '09:35 AM' }],
  isEmpty: false, ...change,
});

const finding = (change = {}) => ({
  signature: 'sig-1', kind: 'violation', rule_id: 'color-contrast', impact: 'serious', wcag_criteria: ['1.4.3'], help: 'Text needs more contrast',
  help_url: 'https://dequeuniversity.com/rules/axe/color-contrast', selector: '#price', html_snippet: '<span id="price">9.99</span>',
  pages: ['https://shop.example/cart'], occurrences: 3, failure_summary: null, ai_explanation: 'The grey price is hard to read.',
  ai_fix: 'Use a darker grey.', ai_source: 'llm', screenshot_path: 'shot-1.png', bug_report_id: 'bug-9', ...change,
});

const a11yReport = {
  id: 'a1', source: 'scan', status: 'completed', error: null, login_status: 'not_requested', gate_status: 'BLOCKED', gate_mode: 'block',
  pages: [{ url: 'https://shop.example/cart', title: 'Cart', error: null }, { url: 'https://shop.example/account', title: null, error: 'requires_login' }],
  findings: [finding(), finding({ signature: 'sig-2', kind: 'needs_review', rule_id: 'video-caption', impact: null, help: 'Videos need captions', bug_report_id: null, screenshot_path: null, ai_fix: null })],
  counts: { critical: 0, serious: 1, moderate: 0, minor: 0, needs_review: 1 }, created_at: '2026-12-07T09:00:00Z',
};

const visualPage = (pageId: string, path: string, status: string, review: string | null, change = {}) => ({
  path_key: path, page_id: pageId, url: `https://shop.example${path}`, status, changed_ratio: status === 'changed' ? 0.0421 : 0,
  size_changed: false, baseline_id: 'b1', baseline_version: 2, ai_verdict: status === 'changed' ? 'likely_bug' : null,
  ai_summary: status === 'changed' ? 'The total moved under the button.' : null, review, error: null, ...change,
});

interface Fake {
  role?: string;
  permissions?: string[];
}

async function fakeBackend(page: Page, { role = 'Tester', permissions = EVERYTHING }: Fake = {}) {
  const writes: { method: string; path: string; body: unknown }[] = [];
  const metricQueries: string[] = [];
  let a11yListPolls = 0;
  let visualReport = {
    id: 'v1', source: 'scan', status: 'completed', error: null, viewport: '1280x720', gate_mode: 'block', gate_status: 'BLOCKED', gate_reason: null,
    threshold_percent: 0.1, created_at: '2026-12-07T08:00:00Z', counts: { changed: 1, new: 0, unchanged: 1, error: 0, skipped: 0 },
    pages: [visualPage('p-cart', '/cart', 'changed', 'pending'), visualPage('p-home', '/', 'unchanged', null)],
  };

  await page.context().addCookies([{ name: 'better-auth.session_token', value: 'made-up', url: 'http://localhost' }]);
  await page.route('**/api/backend-status', (route) => route.fulfill({ json: { reachable: true } }));
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request();
    const method = request.method();
    const url = new URL(request.url());
    const path = url.pathname.replace('/api/v1', '');
    const body = method === 'GET' ? null : request.postDataJSON();
    if (method !== 'GET' && !path.startsWith('/auth')) writes.push({ method, path, body });

    if (path === '/auth/me') return route.fulfill({ json: { id: 'u1', email: 'a@b.c', full_name: 'Ada Tester', role, permissions } });
    if (path === '/auth/authorize') return route.fulfill({ json: { project_id: PROJECT } });
    const project = {
      id: PROJECT, name: 'Shop', description: '', line_of_business: 'general', framework: 'playwright', created_at: '2026-12-01T10:00:00Z',
      target_url: 'https://shop.example/', is_safe_test_environment: false, self_healing_enabled: true,
    };
    if (path === '/projects') return route.fulfill({ json: [project] });
    if (path === `/projects/${PROJECT}`) return route.fulfill({ json: project });
    if (path.endsWith('/releases')) return route.fulfill({ json: [{ id: 'r1', name: 'R1', description: null, status: 'Active' }] });
    if (path === '/releases/r1/cycles') return route.fulfill({ json: [{ id: 'c1', name: 'Sprint 1', description: null, status: 'Active' }] });

    // Dashboards
    if (path === '/dashboard/all-metrics') return route.fulfill({ json: metrics({ totalReqs: 9 }) });
    if (path === `/projects/${PROJECT}/dashboard-metrics`) {
      metricQueries.push(url.search);
      return route.fulfill({ json: url.searchParams.get('scope') === 'cycle' ? metrics({ totalExecutions: 1 }) : metrics() });
    }
    if (path === `/projects/${PROJECT}/requirements`) return route.fulfill({ json: [{ id: 'q1' }] });
    if (path === `/projects/${PROJECT}/scenarios`) return route.fulfill({ json: [{ id: 's1', approved: true }] });
    if (path === `/projects/${PROJECT}/testcases`) return route.fulfill({ json: [{ id: 't1', playwright_script: '' }] });
    if (path === `/projects/${PROJECT}/executions`) return route.fulfill({ status: 403, json: { detail: 'No access' } });

    // Accessibility
    const a11y = `/projects/${PROJECT}/accessibility`;
    if (path === `${a11y}/scan-pages`) {
      return route.fulfill({
        json: {
          pages: [
            { url: 'https://shop.example/', source: 'target_url', skipped_reason: null },
            { url: 'https://shop.example/orders/*', source: 'object_repository', skipped_reason: 'wildcard' },
          ],
          max_pages: 2,
        },
      });
    }
    if (path === `${a11y}/scans`) return route.fulfill({ status: 202, json: { report_id: 'a2', status: 'queued' } });
    if (path === `${a11y}/reports`) {
      a11yListPolls += 1;
      const running = writes.some((write) => write.path === `${a11y}/scans`) && a11yListPolls < 4
        ? [{ id: 'a2', status: 'running', created_at: '2026-12-07T10:00:00Z' }] : [];
      return route.fulfill({ json: { items: [...running, { ...a11yReport, findings: undefined }], total: 1, limit: 20, offset: 0 } });
    }
    if (path === `${a11y}/reports/a1`) return route.fulfill({ json: a11yReport });
    if (path === `${a11y}/reports/a1/screenshots/shot-1.png`) return route.fulfill({ body: PNG, contentType: 'image/png' });

    // Visual
    const visual = `/projects/${PROJECT}/visual`;
    if (path === `${visual}/reports`) return route.fulfill({ json: { items: [{ ...visualReport, pages: undefined }], total: 1, limit: 20, offset: 0 } });
    if (path === `${visual}/reports/v1`) return route.fulfill({ json: visualReport });
    if (path.startsWith(`${visual}/reports/v1/images/`)) return route.fulfill({ body: PNG, contentType: 'image/png' });
    if (path === `${visual}/reports/v1/pages/p-cart/approve`) {
      visualReport = { ...visualReport, gate_status: 'PASS', pages: [visualPage('p-cart', '/cart', 'changed', 'approved'), visualReport.pages[1]] };
      return route.fulfill({ json: visualReport });
    }
    if (path === `${visual}/baselines`) {
      return route.fulfill({
        json: {
          items: [
            { id: 'b1', path_key: '/cart', url: 'https://shop.example/cart', viewport: '1280x720', version: 2, active: true, approved_by: 'u1', approved_at: '2026-12-06T10:00:00Z' },
            { id: 'b2', path_key: '/', url: 'https://shop.example/', viewport: '1280x720', version: 1, active: true, approved_by: null, approved_at: '2026-12-05T10:00:00Z' },
          ],
        },
      });
    }
    if (path === `${visual}/baselines/b1/image`) return route.fulfill({ body: PNG, contentType: 'image/png' });
    if (path === `${visual}/baselines/b1/revert`) return route.fulfill({ json: {} });
    return route.fulfill({ status: 404, json: { detail: `No answer for ${method} ${path}` } });
  });
  return { writes, metricQueries };
}

test('the project dashboard shows FastAPI numbers, and the scope follows the top bar', async ({ page }) => {
  const { metricQueries } = await fakeBackend(page);
  await page.goto(at('dashboard'));
  const numbers = page.getByRole('list', { name: 'Key numbers' });
  await expect(numbers.getByText('60%')).toBeVisible();
  await expect(numbers.getByText('40%')).toBeVisible(); // the fail rate
  await expect(numbers.getByText('UI 6 · API 1 · Manual 1')).toBeVisible();
  await expect(page.getByText('Last execution:')).toContainText('09:35 AM');
  await expect(page.getByRole('cell', { name: 'TC-001 Pay by card' })).toBeVisible();
  await expect(page.getByText('12.3 s')).toBeVisible();

  // No made up trend badges or health dots (dropped on purpose, see verify.md).
  await expect(page.getByText(/this week|% change|Connected|Database Status/)).toHaveCount(0);

  // The workflow: one approved scenario, no script yet. Executions answer 403, which counts as none.
  const workflow = page.getByRole('list').filter({ hasText: 'Requirement analysis' });
  await expect(workflow.getByRole('listitem').filter({ hasText: 'Human scenario approval' })).toContainText('Completed');
  await expect(workflow.getByRole('listitem').filter({ hasText: 'Playwright scripting' })).toContainText('In progress');
  await expect(workflow.getByRole('listitem').filter({ hasText: 'Automated execution' })).toContainText('Pending');

  await page.getByRole('button', { name: 'Test cycle: Sprint 1' }).click();
  await expect(page.getByText('Shop · Test cycle: Sprint 1')).toBeVisible();
  await expect.poll(() => metricQueries).toContain('?scope=cycle&id=c1');
  await page.getByRole('button', { name: 'Release: R1' }).click();
  await expect.poll(() => metricQueries).toContain('?scope=release&id=r1');
});

test('accessibility scans: start, follow, and open a report with its bug link (spec 0011)', async ({ page }) => {
  const { writes } = await fakeBackend(page);
  await page.goto(at('dashboard'));
  const panel = page.locator('[data-slot="card"]').filter({ has: page.getByRole('heading', { name: 'Accessibility scans' }) });

  await panel.getByRole('button', { name: 'Run accessibility scan' }).click();
  const dialog = page.getByRole('dialog', { name: 'Run accessibility scan' });
  await expect(dialog.getByText('skipped, a wildcard pattern cannot be opened (object repository)')).toBeVisible();
  await expect(dialog.getByText('1 of at most 2 pages chosen.')).toBeVisible();
  await expect(dialog.getByRole('checkbox', { name: /Include pages behind login/ })).toBeDisabled();
  await dialog.getByLabel('Add a path').fill('https://evil.example/x');
  await dialog.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(dialog.getByText('Only pages on https://shop.example can be checked.')).toBeVisible();
  await dialog.getByLabel('Add a path').fill('cart');
  await dialog.getByLabel('Add a path').press('Enter');
  await expect(dialog.getByText('2 of at most 2 pages chosen.')).toBeVisible();
  await dialog.getByLabel('Add a path').fill('/account');
  await dialog.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(dialog.getByText('3 of at most 2 pages chosen. Untick some pages to continue.')).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Run accessibility scan' })).toBeDisabled();
  await dialog.getByRole('checkbox', { name: /shop\.example\/account/ }).click();
  await dialog.getByRole('button', { name: 'Run accessibility scan' }).click();
  await expect(page.getByText('Accessibility scan started. The list updates when it finishes.')).toBeVisible();
  expect(writes).toContainEqual({
    method: 'POST', path: `/projects/${PROJECT}/accessibility/scans`,
    body: { paths: ['https://shop.example/', 'https://shop.example/cart'], include_login: false },
  });
  // The running scan shows, then the list asks again until it is gone.
  await expect(panel.getByText('Running')).toBeVisible();
  await expect(panel.getByText('Running')).toBeHidden({ timeout: 15_000 });

  await expect(panel.getByRole('cell', { name: '1 of 2 pages scanned. 1 skipped: needs login' })).toBeVisible();
  await panel.getByRole('button', { name: /^View/ }).click();
  await expect(page.getByRole('heading', { name: /^Scan from/ })).toBeFocused();
  await expect(panel.getByText(/To scan pages that need login, tick/)).toBeVisible();
  await expect(panel.getByRole('heading', { name: 'Violations (1)' })).toBeVisible();
  await expect(panel.getByRole('heading', { name: 'Check manually (1)' })).toBeVisible();
  await panel.getByText('Text needs more contrast').click();
  await expect(panel.getByText('Seen 3 times in this run.').first()).toBeVisible();
  await expect(panel.getByRole('img', { name: 'Screenshot of the element that fails color-contrast' })).toBeVisible();
  await expect(panel.getByRole('link', { name: 'Open bug report' })).toHaveAttribute('href', `${at('bugs')}?report=bug-9`);
});

test('visual checks: review a change, approve it, and show a baseline (spec 0013)', async ({ page }) => {
  const { writes } = await fakeBackend(page);
  await page.goto(at('dashboard'));
  const panel = page.locator('[data-slot="card"]').filter({ has: page.getByRole('heading', { name: 'Visual regression', exact: true }) });

  await expect(panel.getByRole('cell', { name: '1 changed, 0 new, 1 unchanged' })).toBeVisible();
  await panel.getByRole('button', { name: /^View/ }).click();
  await expect(panel.getByRole('button', { name: 'Approve all 1 change' })).toBeVisible();
  await expect(panel.getByText('4.21% changed')).toBeVisible();
  await panel.getByRole('button', { name: 'Review /cart' }).click();
  await expect(panel.getByRole('heading', { name: '/cart', exact: true })).toBeFocused();
  await expect(panel.getByRole('img', { name: 'Approved baseline of /cart' })).toBeVisible();
  await panel.getByRole('radio', { name: 'Diff' }).check();
  await expect(panel.getByRole('img', { name: 'Changed pixels of /cart shown in red' })).toBeVisible();
  await panel.getByRole('radio', { name: 'Slider' }).check();
  await expect(panel.getByRole('slider', { name: 'Reveal the new capture' })).toBeVisible();
  await panel.getByRole('button', { name: 'Approve as new baseline' }).click();
  await expect(page.getByText('Approved. This capture is now the baseline.')).toBeVisible();
  await expect(panel.getByRole('button', { name: /Approve all/ })).toBeHidden();
  expect(writes.map(({ path }) => path)).toContain(`/projects/${PROJECT}/visual/reports/v1/pages/p-cart/approve`);

  await panel.getByText('Baselines (2)').click();
  await expect(panel.getByText('(first capture)')).toBeVisible();
  await panel.getByRole('button', { name: 'Show baseline of /cart' }).click();
  await expect(panel.getByRole('img', { name: 'Baseline v2 of /cart' })).toBeVisible();
  await panel.getByRole('button', { name: 'Revert to v1' }).click();
  await expect(page.getByText('Baseline reverted to the previous version.')).toBeVisible();
});

test('without Executions.edit, scans and reviews are read only (AC-10)', async ({ page }) => {
  await fakeBackend(page, { permissions: ['Dashboard.view', 'Executions.view'] });
  await page.goto(at('dashboard'));
  await expect(page.getByRole('button', { name: 'Run accessibility scan' })).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Run visual check' })).toBeDisabled();
  const visual = page.locator('[data-slot="card"]').filter({ has: page.getByRole('heading', { name: 'Visual regression', exact: true }) });
  await visual.getByRole('button', { name: /^View/ }).click();
  await expect(visual.getByText('4.21% changed')).toBeVisible();
  await expect(visual.getByRole('button', { name: /Approve all/ })).toBeHidden();
  await expect(visual.getByRole('button', { name: /Revert/ })).toBeHidden();
});

test('the dashboard of all projects is for administrators', async ({ page }) => {
  await fakeBackend(page, { role: 'Admin' });
  await page.goto('/dashboard');
  await expect(page.getByText('All projects, combined')).toBeVisible();
  await expect(page.getByRole('row', { name: /Project All projects \(combined\)/ })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Run accessibility scan' })).toHaveCount(0);

  await page.context().clearCookies();
  await fakeBackend(page, { role: 'Tester' });
  await page.goto('/dashboard');
  await expect(page.getByText('Only administrators see all projects together.')).toBeVisible();
});

for (const theme of ['dark', 'light']) {
  test(`the dashboard works at 1024 px and passes the accessibility check, ${theme} theme (AC-21)`, async ({ page }) => {
    test.setTimeout(90_000);
    await page.setViewportSize({ width: 1024, height: 800 });
    await page.addInitScript((value) => localStorage.setItem('theme', value), theme);
    await fakeBackend(page);
    await page.goto(at('dashboard'));
    await expect(page.getByText('Pay by card')).toBeVisible();
    await page.getByRole('button', { name: /^View/ }).first().click();
    await expect(page.getByRole('heading', { name: /^Scan from/ })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
    const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
    expect(violations.map(({ id, nodes }) => [id, nodes.map(({ html }) => html)])).toEqual([]);
  });
}

test('removed visual and accessibility images say why they are gone (spec 0026, AC-16)', async ({ page }) => {
  await fakeBackend(page);
  const gone = (reason: string) => ({ status: 410, json: { code: 'FILE_EXPIRED', reason, retention_days: 7, removed_at: '2026-12-14T08:00:00Z' } });
  await page.route('**/visual/reports/v1/images/current/*', (route) => route.fulfill(gone('age')));
  await page.route('**/accessibility/reports/a1/screenshots/*', (route) => route.fulfill(gone('space')));
  await page.route('**/visual/reports/v1/pages/p-cart/approve', (route) => route.fulfill({
    status: 409, json: { detail: { code: 'IMAGE_EXPIRED', message: 'The capture of this page is no longer available' } },
  }));
  await page.goto(at('dashboard'));
  const card = (name: string) => page.locator('[data-slot="card"]').filter({ has: page.getByRole('heading', { name, exact: true }) });

  const visual = card('Visual regression');
  await visual.getByRole('button', { name: /^View/ }).click();
  await visual.getByRole('button', { name: 'Review /cart' }).click();
  await expect(visual.getByText('Removed after 7 days')).toBeVisible();
  await expect(visual.getByRole('img', { name: 'Approved baseline of /cart' })).toBeVisible();
  await visual.getByRole('button', { name: 'Approve as new baseline' }).click();
  await expect(page.getByText('The capture of this page is no longer available')).toBeVisible();

  const accessibility = card('Accessibility scans');
  await accessibility.getByRole('button', { name: /^View/ }).click();
  await accessibility.getByText('Text needs more contrast').click();
  await expect(accessibility.getByText('Removed early to free space')).toBeVisible();
});
