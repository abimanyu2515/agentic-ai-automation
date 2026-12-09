import { type Page, expect, test } from '@playwright/test';

// Failure analysis on the run, batch, and list pages (spec 0024, AC-13 to AC-15), and the
// golden panel's Jira import, preview edits, Replace warning, hand edits, and promote (spec 0023,
// AC-4, AC-8, AC-10, AC-13, AC-14). Needs only the app: every FastAPI answer is made up here.
const PROJECT = '44444444-4444-4444-8444-444444444444';
const PERMISSIONS = [
  'Executions.view', 'Executions.create', 'Executions.edit', 'TestCases.view', 'TestCases.edit', 'TestCases.approve', 'Scenarios.view',
  'Requirements.view', 'GoldenDataset.view', 'GoldenDataset.create', 'GoldenDataset.edit', 'GoldenDataset.delete',
];

const run = (id: string, change: Record<string, unknown> = {}) => ({
  id, test_case_id: 't1', status: 'failed', duration_seconds: 2, error_message: 'Assertion failed', screenshot_path: null, video_path: null,
  trace_path: null, executed_at: '2026-12-09T10:00:00Z', test_cycle_id: null, batch_id: null, failure_category: null,
  root_cause_summary: null, trace_analysis: null, screenshot_findings: null, suggest_retry: null, retest_pending_candidate: null,
  failing_step: null, evidence: null, confidence: null, flaky_score: null, frontend_error_detected: null, frontend_error_details: null,
  run_history_summary: null, jira_bug_id: null, jira_bug_url: null, bug_report_id: null, heal_rerun_of: null, heal_ids: null,
  analysis_status: 'pending', analyzed_at: null, ...change,
});
const landed = { analysis_status: 'done', failure_category: 'Product Bug', root_cause_summary: 'The total adds tax twice' };

const golden = (id: string, ref: string, source = 'upload') => ({
  id, ref_id: ref, title: `Golden ${ref}`, preconditions: [], steps: ['Open', 'Check'], expected_result: 'Works', source, source_ref: null,
  ai_provenance: {}, created_at: '2026-12-09T09:00:00Z', updated_at: '2026-12-09T09:00:00Z',
});

async function fakeBackend(page: Page) {
  const writes: { method: string; path: string; body: any }[] = [];
  let detailReads = 0;
  let cases = [golden('g1', 'GD-001'), golden('g2', 'GD-002', 'manual'), golden('g3', 'GD-003', 'promote')];

  await page.context().addCookies([{ name: 'agentic_access', value: 'made-up', url: 'http://localhost' }]);
  await page.route('**/api/backend-status', (route) => route.fulfill({ json: { reachable: true } }));
  await page.route('**/api/status?*', (route) => route.fulfill({ json: { executions: [], queue: [], current: null, busy: false, workspaceIds: [] } }));
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request();
    const method = request.method();
    const url = new URL(request.url());
    const path = url.pathname.replace('/api/v1', '');
    const body = method === 'GET' || method === 'DELETE' ? null : request.postDataJSON();
    if (method !== 'GET' && !path.startsWith('/auth')) writes.push({ method, path, body });

    if (path === '/auth/me') return route.fulfill({ json: { id: 'u1', email: 'a@b.c', full_name: 'Ada Tester', role: 'Tester', permissions: PERMISSIONS } });
    if (path === '/auth/authorize') return route.fulfill({ json: { project_id: PROJECT } });
    if (path === '/auth/refresh') return route.fulfill({ json: {} });
    const project = {
      id: PROJECT, name: 'Shop', description: '', line_of_business: 'general', framework: 'playwright', created_at: '2026-12-01T10:00:00Z',
      target_url: null, is_safe_test_environment: false, self_healing_enabled: true, jira_project_key: 'SHOP',
    };
    if (path === '/projects') return route.fulfill({ json: [project] });
    if (path === `/projects/${PROJECT}`) return route.fulfill({ json: project });
    if (path.endsWith('/releases')) return route.fulfill({ json: [] });
    if (path.endsWith('/cycles')) return route.fulfill({ json: [] });
    if (path.includes('/agent-activity/')) return route.fulfill({ json: { steps: [] } });
    if (path.endsWith('/requirements')) {
      return route.fulfill({ json: [{ id: 'req-1', title: 'Checkout', requirement_id: 'REQ-1', requirement_title: 'Checkout', description: '', uploaded_at: '2026-12-01T10:00:00Z', priority: 'high', business_domain: 'general', jira_issue_key: null, jira_issue_url: null, release_id: null }] });
    }
    if (path.endsWith('/scenarios')) {
      return route.fulfill({ json: [{ id: 's1', requirement_id: 'req-1', scenario_ref_id: 'S1', scenario_name: 'Pay', description: '', priority: 'medium', path_type: 'happy_path', confidence: 0.9, approved: true, rejected: false, reviewer: null, approved_at: null, jira_issue_key: null, jira_issue_url: null, jira_sync_status: null }] });
    }
    if (path.endsWith('/testcases/golden-dataset-comparison')) return route.fulfill({ json: {} });
    if (path.endsWith('/testcases')) {
      return route.fulfill({ json: [{ id: 't1', scenario_id: 's1', test_case_ref_id: 'US01-TC01', title: 'Checkout', preconditions: [], steps: ['Pay'], expected_result: 'Paid', priority: 'medium', status: 'approved', confidence: 0.8, evaluation_status: 'approved', evaluation_reason: null, playwright_script: null, script_validation_status: 'unverified', script_validation_attempts: 0, script_validation_completed_at: null, script_validation_diagnostic: null, jira_issue_key: null, jira_issue_url: null, jira_sync_status: null, test_data_sets: [], latest_script_heal: null }] });
    }

    // Runs: the analysis of run-1 lands on the second read of its details.
    if (path.endsWith('/healing-runs')) return route.fulfill({ json: [] });
    if (path.includes('/healing-runs/')) return route.fulfill({ status: 404, json: { detail: 'Healing run not found' } });
    if (path.endsWith('/executions/run-1')) {
      detailReads += 1;
      return route.fulfill({ json: { execution: run('run-1', detailReads > 1 ? landed : {}), logs: [], report: {} } });
    }
    if (path.endsWith('/executions')) {
      if (url.searchParams.get('batch_id') === 'batch-1') {
        return route.fulfill({ json: [run('b1', { batch_id: 'batch-1' }), run('b2', { batch_id: 'batch-1', ...landed, analysis_status: 'fallback' })] });
      }
      return route.fulfill({ json: [run('run-1'), run('run-2', { ...landed, analysis_status: 'fallback', executed_at: '2026-12-09T09:00:00Z' })] });
    }
    if (path.endsWith('/batches/batch-1/stream')) return route.fulfill({ status: 404, json: { detail: 'Batch not found' } });

    // Golden cases.
    if (path.endsWith('/golden-cases') && method === 'GET') {
      const limit = Number(url.searchParams.get('limit') ?? 50);
      return route.fulfill({
        json: {
          items: cases.slice(0, limit), total: cases.length,
          counts_by_source: { upload: cases.filter((item) => item.source === 'upload').length, manual: cases.filter((item) => item.source === 'manual').length, promote: cases.filter((item) => item.source === 'promote').length, jira: 0 },
          summary: { count: cases.length, average_score: null, scored_count: 0, coverage_gaps: null },
        },
      });
    }
    if (path.endsWith('/golden-cases') && method === 'POST') {
      cases = [...cases, { ...golden('g9', body.ref_id ?? 'GD-009', 'manual'), title: body.title }];
      return route.fulfill({ status: 201, json: cases.at(-1) });
    }
    if (path.endsWith('/golden-cases/import/jira/preview')) {
      return route.fulfill({
        json: {
          source_ref: body.jql, counts: { valid: 1, invalid: 1 }, warnings: [],
          rows: [
            { ref_id: 'SHOP-1', title: 'Pay by card', preconditions: [], steps: ['Pay'], expected_result: 'Paid', errors: [], ai_provenance: {}, source_ref: 'SHOP-1' },
            { ref_id: 'SHOP-2', title: 'Refund', preconditions: [], steps: [], expected_result: 'Refunded', errors: ['At least one step is required'], ai_provenance: {}, source_ref: 'SHOP-2' },
          ],
        },
      });
    }
    if (path.endsWith('/golden-cases/import/confirm')) return route.fulfill({ json: { added: body.rows.length, updated: 0, deleted: 0, skipped: 0 } });
    if (path.endsWith('/golden-cases/promote')) return route.fulfill({ json: { promoted: 1, refreshed: 0, skipped: [] } });
    if (path.includes('/golden-cases/') && method === 'PUT') {
      cases = cases.map((item) => (path.endsWith(item.id) ? { ...item, title: body.title } : item));
      return route.fulfill({ json: cases.find((item) => path.endsWith(item.id)) });
    }
    if (path.includes('/golden-cases/') && method === 'DELETE') {
      cases = cases.filter((item) => !path.endsWith(item.id));
      return route.fulfill({ status: 204, body: '' });
    }
    return route.fulfill({ status: 404, json: { detail: `No answer for ${method} ${path}` } });
  });
  return { writes };
}

// The first visit of a page compiles it in `next dev`, and the analysis polls every 5 seconds.
test.setTimeout(120_000);
const at = (view: string) => `/projects/${PROJECT}/${view}`;

test('a run shows "Analysis running", then the category without a reload (AC-13)', async ({ page }) => {
  await fakeBackend(page);
  await page.goto(at('executions/run-1'));
  await expect(page.getByRole('status').filter({ hasText: 'Analysis running' })).toBeVisible();
  await expect(page.getByText('Product Bug')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText('The total adds tax twice')).toBeVisible();
  await expect(page.getByText('Analysis running')).toHaveCount(0);
});

test('the run list tags a pending row "Analysing" and a fallback one (AC-14)', async ({ page }) => {
  await fakeBackend(page);
  await page.goto(at('executions'));
  const rows = page.getByRole('table').last().getByRole('row');
  await expect(rows.nth(1)).toContainText('Analysing');
  await expect(rows.nth(2)).toContainText('Product Bug');
  await expect(rows.nth(2)).toContainText('Fallback analysis');
});

test('a batch reads only its own runs and tags each failed one (AC-15, AC-16)', async ({ page }) => {
  await fakeBackend(page);
  const asked = page.waitForRequest((request) => request.url().includes('/executions?batch_id=batch-1'));
  await page.goto(at('batches/batch-1'));
  await asked;
  const rows = page.getByRole('table').getByRole('row');
  await expect(rows.nth(1)).toContainText('Analysing');
  await expect(rows.nth(2)).toContainText('Fallback analysis');
});

test('Jira import starts from the project key, and a fixed preview row is stored (AC-4, AC-8)', async ({ page }) => {
  const { writes } = await fakeBackend(page);
  await page.goto(at('test-cases'));
  await page.getByRole('button', { name: 'Import from Jira' }).click();
  await expect(page.getByLabel('JQL query')).toHaveValue('project = SHOP AND issuetype = Test');
  await page.getByRole('button', { name: 'Preview' }).click();

  await expect(page.getByText('1 valid, 1 with errors')).toBeVisible();
  await page.getByLabel('Steps, one per line, row 2').fill('1. Open the order\n2. Refund it');
  await expect(page.getByText('2 valid, 0 with errors')).toBeVisible();
  await page.getByRole('button', { name: 'Merge 2 rows' }).click();
  await expect(page.getByText('Golden cases: 2 added')).toBeVisible();

  const confirm = writes.find(({ path }) => path.endsWith('/import/confirm'))!;
  expect(confirm.body).toMatchObject({ mode: 'merge', source: 'jira', source_ref: 'project = SHOP AND issuetype = Test' });
  expect(confirm.body.rows[1]).toMatchObject({ ref_id: 'SHOP-2', steps: ['Open the order', 'Refund it'], source_ref: 'SHOP-2' });
  expect(confirm.body.rows[1].errors).toBeUndefined();
});

test('Replace says what it deletes before anything is sent (AC-10)', async ({ page }) => {
  const { writes } = await fakeBackend(page);
  await page.goto(at('test-cases'));
  await page.getByRole('button', { name: 'Import from Jira' }).click();
  await page.getByRole('button', { name: 'Preview' }).click();
  await page.getByLabel(/Replace/).check();
  await page.getByRole('button', { name: 'Replace 1 row' }).click();
  await expect(page.getByRole('alertdialog')).toContainText('This deletes 3 golden cases (1 added by hand, 1 promoted) and adds 1.');
  await page.getByRole('button', { name: 'Cancel' }).last().click();
  expect(writes.some(({ path }) => path.endsWith('/import/confirm'))).toBe(false);
});

test('golden cases are added, edited, and deleted by hand (AC-13)', async ({ page }) => {
  const { writes } = await fakeBackend(page);
  await page.goto(at('test-cases'));

  await page.getByRole('button', { name: 'Add case' }).click();
  await page.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(page.getByRole('dialog').getByRole('alert')).toContainText('Title is required');
  await page.getByLabel('Title').fill('Pay with a voucher');
  await page.getByLabel('Steps, one per line').fill('Open\nPay');
  await page.getByLabel('Expected result').fill('Paid');
  await page.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(page.getByText('Golden case added')).toBeVisible();
  expect(writes.find(({ method, path }) => method === 'POST' && path.endsWith('/golden-cases'))!.body)
    .toEqual({ ref_id: null, title: 'Pay with a voucher', preconditions: [], steps: ['Open', 'Pay'], expected_result: 'Paid' });

  await page.getByRole('button', { name: 'Show golden cases' }).click();
  await page.getByRole('button', { name: 'Edit golden case GD-001' }).click();
  await expect(page.getByLabel('Title')).toHaveValue('Golden GD-001');
  await page.getByLabel('Title').fill('Pay by card');
  await page.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByRole('cell', { name: 'Pay by card' })).toBeVisible();

  await page.getByRole('button', { name: 'Delete golden case GD-002' }).click();
  await page.getByRole('alertdialog').getByRole('button', { name: 'Delete' }).click();
  await expect(page.getByRole('cell', { name: 'GD-002' })).toHaveCount(0);
});

test('selected test cases are promoted to golden (AC-14)', async ({ page }) => {
  const { writes } = await fakeBackend(page);
  await page.goto(at('test-cases'));
  await page.getByRole('checkbox', { name: 'Select Checkout' }).click();
  await page.getByRole('button', { name: 'Promote to golden' }).click();
  await expect(page.getByText('Golden cases: 1 promoted, 0 refreshed')).toBeVisible();
  expect(writes.find(({ path }) => path.endsWith('/golden-cases/promote'))!.body).toEqual({ test_case_ids: ['t1'] });
});
