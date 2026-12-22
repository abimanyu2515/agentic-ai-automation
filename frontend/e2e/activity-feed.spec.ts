import { type Page, expect, test } from '@playwright/test';

// The Activity card on both dashboards (spec dashboard-activity-feed, task 7: AC-1, AC-2,
// plus AC-3, AC-6, AC-7, AC-8 and AC-13 in the browser). Needs only the app. FastAPI is made up here.
const SHOP = '55555555-5555-4555-8555-555555555555';
const DOCS = '66666666-6666-4666-8666-666666666666';
const EVERYTHING = ['Dashboard.view', 'Executions.view', 'Requirements.view', 'Scenarios.view', 'TestCases.view'];
const NOW = new Date('2026-12-21T10:00:00Z');
const ago = (minutes: number) => new Date(NOW.getTime() - minutes * 60_000).toISOString();

const metrics = {
  totalReqs: 3, totalScenarios: 6, totalTestCases: 8, totalExecutions: 5, passRatio: '60%', coveragePct: '75%',
  uiCount: 6, apiCount: 1, manualCount: 1, passedCount: 3, failedCount: 2, yetToExecuteCount: 3,
  approvedCount: 4, rejectedCount: 1, pendingCount: 1, trendLabels: ['Dec 20'], trendPassed: [2], trendFailed: [1],
  domainLabels: ['general'], domainCountsData: [3], priorityHighCount: 2, priorityMediumCount: 5, priorityLowCount: 1,
  defectOpenCount: 1, defectResolvedCount: 0, defectRetestCount: 1, defectClosedCount: 3,
  recentExecutions: [{ id: 'e1', test_case_id: 't1', tcName: 'Pay by card', tcCustomId: 'TC-001', status: 'passed', duration_seconds: 12, executed_at: '09:35 AM' }],
  isEmpty: false,
};

const item = (id: string, minutesAgo: number, change: Record<string, unknown> = {}) => ({
  id, timestamp: ago(minutesAgo), category: 'authoring', summary: `Entry ${id}`, outcome: null,
  actor: { kind: 'user', name: 'Ana Silva' }, project: { id: SHOP, name: 'Shop' }, record: null, ...change,
});

const RUN = item('run', 5, {
  category: 'runs', summary: 'Run of US01-TC01 passed in 12 s', outcome: 'passed',
  record: { type: 'execution', id: 'e1', requirement_id: null },
});
const HEAL = item('heal', 90, {
  category: 'quality', summary: 'Self healing updated a locator on /cart',
  actor: { kind: 'source', name: 'Self healing' }, record: { type: 'object_repository', id: null, requirement_id: null },
});
const PLAIN = item('scan', 180, { category: 'quality', summary: 'Ran an accessibility scan', actor: { kind: 'system', name: 'System' } });
const OLDER = item('old', 60 * 26, { category: 'approvals', summary: 'Approved test case US01-TC01 Pay by card' });

type Answer = { status?: number; json?: unknown };
interface Fake {
  role?: string;
  /** Answers for the project feed, by cursor ('' is the first page). Defaults to two pages. */
  projectFeed?: (cursor: string) => Answer;
}

async function fakeBackend(page: Page, { role = 'Tester', projectFeed }: Fake = {}) {
  const feedRequests: string[] = [];
  await page.context().addCookies([{ name: 'better-auth.session_token', value: 'made-up', url: 'http://localhost' }]);
  await page.route('**/api/backend-status', (route) => route.fulfill({ json: { reachable: true } }));
  await page.route('**/api/v1/**', async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace('/api/v1', '');
    const cursor = url.searchParams.get('cursor') ?? '';

    if (path === '/auth/me') return route.fulfill({ json: { id: 'u1', email: 'a@b.c', full_name: 'Ana Silva', role, permissions: EVERYTHING } });
    if (path === '/auth/authorize') return route.fulfill({ json: { project_id: SHOP } });
    const project = {
      id: SHOP, name: 'Shop', description: '', line_of_business: 'general', framework: 'playwright', created_at: '2026-12-01T10:00:00Z',
      target_url: 'https://shop.example/', is_safe_test_environment: false, self_healing_enabled: true,
    };
    if (path === '/projects') return route.fulfill({ json: [project] });
    if (path === `/projects/${SHOP}`) return route.fulfill({ json: project });
    if (path.endsWith('/releases')) return route.fulfill({ json: [{ id: 'r1', name: 'R1', description: null, status: 'Active' }] });
    if (path === '/releases/r1/cycles') return route.fulfill({ json: [{ id: 'c1', name: 'Sprint 1', description: null, status: 'Active' }] });
    if (path === '/dashboard/all-metrics' || path === `/projects/${SHOP}/dashboard-metrics`) return route.fulfill({ json: metrics });

    if (path === `/projects/${SHOP}/activity`) {
      feedRequests.push(url.search);
      const answer = projectFeed?.(cursor)
        ?? (cursor === 'page-2' ? { json: { items: [OLDER], next_cursor: null } } : { json: { items: [RUN, HEAL, PLAIN], next_cursor: 'page-2' } });
      return route.fulfill({ status: answer.status ?? 200, json: answer.json });
    }
    if (path === '/dashboard/activity') {
      feedRequests.push(`all${url.search}`);
      return route.fulfill({
        json: {
          items: [RUN, item('docs', 20, { summary: 'Added requirement Search', project: { id: DOCS, name: 'Docs' }, record: { type: 'requirement', id: 'q9', requirement_id: null } })],
          next_cursor: null,
        },
      });
    }
    // Workflow lists, scans, and anything else the dashboard reads: empty or none.
    if (path.endsWith('/reports')) return route.fulfill({ json: { items: [], total: 0, limit: 20, offset: 0 } });
    if (path.endsWith('/baselines')) return route.fulfill({ json: { items: [] } });
    if (/\/(requirements|scenarios|testcases|executions)$/.test(path)) return route.fulfill({ json: [] });
    return route.fulfill({ status: 404, json: { detail: `No answer for ${path}` } });
  });
  return { feedRequests };
}

const activityCard = (page: Page) => page.locator('[data-slot="card"]').filter({ has: page.getByRole('heading', { name: 'Activity', exact: true }) });
const cardOf = (page: Page, name: string) => page.locator('[data-slot="card"]').filter({ has: page.getByRole('heading', { name, exact: true }) });

test.beforeEach(async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.clock.install({ time: NOW });
});

// covers: AC-1, AC-3, AC-6, AC-8
test('the project dashboard shows the whole project feed in its own row, with Load more and links', async ({ page }) => {
  const { feedRequests } = await fakeBackend(page);
  await page.goto(`/projects/${SHOP}/dashboard`);
  const card = activityCard(page);
  await expect(card.getByText('Whole project')).toBeVisible();
  const entries = card.getByRole('list', { name: 'Activity' }).getByRole('listitem');
  await expect(entries).toHaveCount(3);
  await expect(cardOf(page, 'Workflow progress').getByText('Requirement analysis')).toBeVisible();

  // AC-1: a full width row after Workflow progress (measured once both have loaded).
  const feedBox = (await card.boundingBox())!;
  const workflowBox = (await cardOf(page, 'Workflow progress').boundingBox())!;
  expect(feedBox.y).toBeGreaterThan(workflowBox.y + workflowBox.height - 1);
  expect(Math.abs(feedBox.width - workflowBox.width)).toBeLessThan(2);

  // AC-3: summary, actor, a relative <time> with the exact instant, category, and the outcome.
  const run = entries.filter({ hasText: 'Run of US01-TC01 passed in 12 s' });
  await expect(run).toContainText('Ana Silva');
  await expect(run).toContainText('Runs');
  await expect(run.getByText('Passed', { exact: true })).toBeVisible();
  const time = run.locator('time');
  await expect(time).toHaveText('5 minutes ago');
  await expect(time).toHaveAttribute('datetime', ago(5));
  await expect(time).toHaveAttribute('title', /\S/);
  await expect(entries.filter({ hasText: 'locator on /cart' })).toContainText('Self healing');
  await expect(entries.filter({ hasText: 'Ran an accessibility scan' })).toContainText('System');

  // AC-8: a record opens its page; no record is plain text.
  await expect(card.getByRole('link', { name: 'Run of US01-TC01 passed in 12 s' })).toHaveAttribute('href', `/projects/${SHOP}/executions/e1`);
  await expect(card.getByRole('link', { name: 'Self healing updated a locator on /cart' })).toHaveAttribute('href', `/projects/${SHOP}/object-repository`);
  await expect(card.getByRole('link', { name: 'Ran an accessibility scan' })).toHaveCount(0);

  // AC-6: Load more asks for the next page by cursor, then hides at the end.
  await card.getByRole('button', { name: 'Load more' }).click();
  await expect(entries).toHaveCount(4);
  await expect(entries.last()).toContainText('Approved test case US01-TC01 Pay by card');
  await expect(entries.last().locator('time')).toHaveText('yesterday');
  await expect(card.getByRole('button', { name: 'Load more' })).toBeHidden();
  expect(feedRequests).toContain('?cursor=page-2');

  // AC-1: the release and cycle tabs do not change the feed.
  const before = feedRequests.length;
  await page.getByRole('button', { name: 'Test cycle: Sprint 1' }).click();
  await expect(page.getByText('Shop · Test cycle: Sprint 1')).toBeVisible();
  await expect(entries).toHaveCount(4);
  expect(feedRequests.slice(before).every((search) => !search.includes('scope'))).toBe(true);
});

// covers: AC-7, AC-13
test('the feed polls every 30 seconds and keeps its entries when a poll fails', async ({ page }) => {
  let polls = 0;
  let failing = false;
  await fakeBackend(page, {
    projectFeed: () => {
      polls += 1;
      if (failing) return { status: 500, json: { detail: 'down' } };
      return { json: { items: polls > 1 ? [item('new', 0, { summary: 'Added requirement Refunds' }), RUN] : [RUN], next_cursor: null } };
    },
  });
  await page.goto(`/projects/${SHOP}/dashboard`);
  const card = activityCard(page);
  await expect(card.getByText('Run of US01-TC01 passed in 12 s')).toBeVisible();

  await page.clock.fastForward('00:31');
  await expect(card.getByRole('listitem').first()).toContainText('Added requirement Refunds');

  failing = true;
  await page.clock.fastForward('00:31');
  await expect(card.getByText('Couldn\'t refresh. Trying again shortly.')).toBeVisible({ timeout: 15_000 });
  await expect(card.getByText('Added requirement Refunds')).toBeVisible();

  failing = false;
  await page.clock.fastForward('00:31');
  await expect(card.getByText('Couldn\'t refresh. Trying again shortly.')).toBeHidden({ timeout: 15_000 });
});

// covers: AC-13
test('an empty project says so, and a failed first load offers Retry', async ({ page }) => {
  let calls = 0;
  await fakeBackend(page, {
    projectFeed: () => {
      calls += 1;
      return calls === 1 ? { status: 500, json: { detail: 'down' } } : { json: { items: [], next_cursor: null } };
    },
  });
  await page.goto(`/projects/${SHOP}/dashboard`);
  const card = activityCard(page);
  await expect(card.getByText('Activity could not be loaded')).toBeVisible({ timeout: 15_000 });
  await card.getByRole('button', { name: 'Retry' }).click();
  await expect(card.getByText('No activity yet. What you and your team do in this project appears here.')).toBeVisible();
});

// covers: AC-2, AC-8
test('the all projects dashboard shows every project\'s feed beside Recent executions', async ({ page }) => {
  const { feedRequests } = await fakeBackend(page, { role: 'Admin' });
  await page.goto('/dashboard');
  const card = activityCard(page);
  await expect(card.getByText('Every project you can open')).toBeVisible();
  await expect(card.getByRole('list', { name: 'Activity' }).getByRole('listitem')).toHaveCount(2);
  expect(feedRequests).toContain('all');

  // Half the row, level with Recent executions.
  const feedBox = (await card.boundingBox())!;
  const recentBox = (await cardOf(page, 'Recent executions').boundingBox())!;
  expect(Math.abs(feedBox.y - recentBox.y)).toBeLessThan(2);
  expect(feedBox.x).toBeGreaterThan(recentBox.x + recentBox.width - 1);
  expect(Math.abs(feedBox.width - recentBox.width)).toBeLessThan(2);

  // Each entry names its project, and links into that project.
  const entries = card.getByRole('list', { name: 'Activity' }).getByRole('listitem');
  await expect(entries.filter({ hasText: 'Run of US01-TC01' })).toContainText('Shop');
  await expect(entries.filter({ hasText: 'Added requirement Search' })).toContainText('Docs');
  await expect(card.getByRole('link', { name: 'Added requirement Search' })).toHaveAttribute('href', `/projects/${DOCS}/requirements`);
});
