import { type Page, expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

// Token utilization, LangSmith, and Master Settings (spec 0014, task 11: AC-10, AC-11, AC-21).
// Needs only the app. FastAPI is made up here.
const PROJECT = '55555555-5555-4555-8555-555555555555';
const EVERYTHING: string[] = []; // Superadmin passes every check.

const totals = {
  calls: 40, prompt_tokens: 30000, completion_tokens: 12000, total_tokens: 42000, cost_usd: 12.5, avg_tokens_per_call: 1050,
  avg_cost_per_call: 0.3125, avg_latency_ms: 1250, errors: 2, error_rate: 0.05, retries: 3, unpriced_calls: 0,
};
const breakdownRow = (key: string, cost: number, change = {}) => ({
  ...totals, key, cost_usd: cost, cost_share_pct: 50, models: ['llama'], stage: 'Scenarios', ...change,
});
const call = (id: string, change = {}) => ({
  id, created_at: '2026-12-07T10:00:00Z', agent: 'scenario_agent', operation: 'generate_scenarios', project_id: PROJECT,
  requirement_id: null, test_case_id: null, run_id: 'run-1', role: 'analysis', provider: 'groq', model: 'llama',
  prompt_tokens: 900, completion_tokens: 300, input_cost_usd: 0.2, output_cost_usd: 0.1, cost_usd: 0.3, price_source: 'litellm',
  priced: true, latency_ms: 800, status: 'success', attempt: 1, error_type: null, ...change,
});

interface Fake {
  role?: string;
  permissions?: string[];
}

async function fakeBackend(page: Page, { role = 'Superadmin', permissions = EVERYTHING }: Fake = {}) {
  const writes: { method: string; path: string; body: unknown }[] = [];
  const reads: string[] = [];
  let isDeleted = false;
  let tools = [{ id: 't1', tool_type: 'adio', tool_name: 'Adio Integration', api_url: 'https://api.adio.com', description: 'Old one' }];
  let usageSettings = { monthly_budget_usd: 0, alert_threshold_pct: 80, pricing_overrides: { kept: { input_per_1m: 1, output_per_1m: 2 } } };

  await page.context().addCookies([{ name: 'better-auth.session_token', value: 'made-up', url: 'http://localhost' }]);
  await page.route('**/api/backend-status', (route) => route.fulfill({ json: { reachable: true } }));
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request();
    const method = request.method();
    const url = new URL(request.url());
    const path = url.pathname.replace('/api/v1', '');
    const body = method === 'GET' ? null : request.postDataJSON();
    if (method === 'GET') reads.push(`${path}${url.search}`);
    else if (!path.startsWith('/auth')) writes.push({ method, path, body });

    if (path === '/auth/me') return route.fulfill({ json: { id: 'u1', email: 'a@b.c', full_name: 'Ada Admin', role, permissions } });
    if (path === '/auth/authorize') return route.fulfill({ json: { project_id: PROJECT } });
    const project = {
      id: PROJECT, name: 'Shop', description: '', line_of_business: 'general', framework: 'playwright', created_at: '2026-12-01T10:00:00Z',
      target_url: 'https://shop.test', target_username: 'ada', is_safe_test_environment: false, self_healing_enabled: true,
      a11y_enabled: true, a11y_gate_mode: 'warn', a11y_block_severity: 'serious', visual_enabled: false, visual_gate_mode: 'warn',
      visual_threshold_percent: 0.1, visual_mask_selectors: [],
    };
    if (path === '/projects') return route.fulfill({ json: isDeleted ? [] : [project] });
    if (path === `/projects/${PROJECT}` && isDeleted) return route.fulfill({ status: 404, json: { detail: 'Project not found' } });
    if (path === `/projects/${PROJECT}` && method === 'DELETE') {
      isDeleted = true;
      return route.fulfill({ json: { detail: 'Project deleted successfully' } });
    }
    if (path === `/projects/${PROJECT}` && method === 'GET') return route.fulfill({ json: project });
    if (path === `/projects/${PROJECT}` && method === 'PUT') return route.fulfill({ json: { ...project, target_url: (body as any).target_url } });
    if (path.endsWith('/releases')) return route.fulfill({ json: [] });

    // LangSmith
    if (path === `/projects/${PROJECT}/traces`) {
      return route.fulfill({
        json: {
          provider: 'groq', model: 'llama', total_tokens: 42000, estimated_cost_usd: 12.5,
          traces: [{ agent: 'scenario_agent', calls: 12, latency_sec: 9.6, tokens: 20000, cost: 6.25 }],
        },
      });
    }

    // Token usage
    if (path === '/token-usage/summary') {
      return route.fulfill({
        json: {
          ...totals, previous: { ...totals, cost_usd: 10 }, deltas: { cost_usd: 25, calls: -10 }, unpriced_models: ['mystery-model'],
          budget: {
            monthly_budget_usd: usageSettings.monthly_budget_usd, alert_threshold_pct: usageSettings.alert_threshold_pct, month_to_date_usd: 12.5,
            projected_month_end_usd: 40, used_pct: usageSettings.monthly_budget_usd ? 12.5 : 0, projected_pct: 40,
            state: usageSettings.monthly_budget_usd ? 'ok' : 'none',
          },
        },
      });
    }
    if (path === '/token-usage/periods') {
      const costs = { today: 1.11, yesterday: 2.22, this_week: 3.33, last_week: 4.44, this_month: 5.55, last_month: 6.66 };
      return route.fulfill({
        json: {
          tz: 'UTC',
          periods: Object.entries(costs).map(([key, cost]) => ({ ...totals, key, cost_usd: cost, start: '2026-12-07T00:00:00Z', end: '2026-12-08T00:00:00Z' })),
        },
      });
    }
    if (path === '/token-usage/timeseries') {
      return route.fulfill({
        json: {
          bucket: 'day', split_by: url.searchParams.get('split_by') || null, labels: ['2026-12-06T00:00:00Z', '2026-12-07T00:00:00Z'],
          series: [
            { key: 'scenario_agent', tokens: [100, 200], calls: [1, 2], cost_usd: [1, 2] },
            { key: 'test_case_agent', tokens: [50, 60], calls: [1, 1], cost_usd: [0.5, 0.6] },
          ],
        },
      });
    }
    if (path === '/token-usage/breakdown') {
      const groupBy = url.searchParams.get('group_by');
      const rows = groupBy === 'model'
        ? [breakdownRow('llama', 10), breakdownRow('gpt-4.1', 2.5)]
        : [breakdownRow('scenario_agent', 10), breakdownRow('test_case_agent', 2.5, { unpriced_calls: 1 })];
      return route.fulfill({ json: { group_by: groupBy, rows } });
    }
    if (path === '/token-usage/calls') {
      return route.fulfill({ json: { page: Number(url.searchParams.get('page')), page_size: 25, total: 2, items: [call('c1'), call('c2', { status: 'error', attempt: 2, error_type: 'Timeout' })] } });
    }
    if (path === '/token-usage/facets') {
      return route.fulfill({ json: { agent: ['scenario_agent', 'test_case_agent'], model: ['llama', 'gpt-4.1'], role: ['analysis'], status: ['success', 'error'] } });
    }
    if (path === '/token-usage/export.csv') return route.fulfill({ contentType: 'text/csv', body: 'id,agent\nc1,scenario_agent\n' });
    if (path === '/token-usage/pricing') {
      return route.fulfill({
        json: [
          { provider: 'groq', model: 'llama', model_string: 'groq/llama', roles: ['analysis'], input_per_1m: 0.1, output_per_1m: 0.2, source: 'litellm' },
          { provider: 'x', model: 'kept', model_string: 'x/kept', roles: [], input_per_1m: 1, output_per_1m: 2, source: 'override' },
        ],
      });
    }
    if (path === '/token-usage/settings' && method === 'GET') return route.fulfill({ json: usageSettings });
    if (path === '/token-usage/settings' && method === 'PUT') {
      usageSettings = body as typeof usageSettings;
      return route.fulfill({ json: usageSettings });
    }

    // Settings
    const settings = {
      llm: { provider: 'groq', model: 'llama', temperature: 0.2, api_base: null },
      llm_roles: { analysis: { provider: 'groq', models: ['llama'], max_concurrent: 2, min_interval_seconds: 1, cooldown_seconds: 30, max_wait_seconds: 120 } },
      workflow: { mode: 'langgraph', human_review_enabled: true, evaluation_threshold: 0.75 },
      browser: { type: 'chromium', headless: true },
      rag: { enabled: false, vector_db_provider: 'chroma', ragflow_api_base: 'http://localhost:9380', ragflow_api_key_set: true },
      evaluation: { duplicate_similarity_threshold: 0.75, relevance_rejection_threshold: 0.3 },
      jira: { base_url: 'https://jira.test', email: 'qa@shop.test', api_token: 'tok', project_key: 'SHOP', default_issue_type: 'Story', verify_ssl: true, resolved_statuses: ['Done'] },
    };
    if (path === '/settings' && method === 'GET') return route.fulfill({ json: settings });
    if (path === '/settings' && method === 'PUT') return route.fulfill({ json: { status: 'success', settings } });
    if (path === '/external-tools' && method === 'GET') return route.fulfill({ json: tools });
    if (path === '/external-tools' && method === 'POST') {
      const tool = { id: 't2', ...(body as any) };
      tools = [...tools, tool];
      return route.fulfill({ status: 201, json: tool });
    }
    if (path === '/external-tools/t1') {
      tools = tools.filter(({ id }) => id !== 't1');
      return route.fulfill({ json: { status: 'success' } });
    }
    if (path === '/admin/roles') return route.fulfill({ json: [{ id: 'r-admin', name: 'Admin' }, { id: 'r-tester', name: 'Tester' }] });
    if (path === '/admin/permissions' && method === 'GET') {
      return route.fulfill({
        json: {
          permissions: [
            { id: 'p1', module: 'Dashboard', action: 'view' }, { id: 'p2', module: 'Executions', action: 'view' },
            { id: 'p3', module: 'Knowledge', action: 'create' },
          ],
          role_permissions: [{ role_id: 'r-tester', permission_id: 'p1' }, { role_id: 'r-admin', permission_id: 'p3' }],
        },
      });
    }
    if (path === '/admin/permissions') return route.fulfill({ json: { status: 'success' } });
    if (path === '/admin/users/pending' && method === 'GET') {
      return route.fulfill({ json: [
        { id: 'u5', email: 'pat@shop.test', full_name: 'Pat Pending', email_verified: true, providers: ['email'], created_at: '2026-12-20T10:00:00Z' },
        { id: 'u6', email: 'gil@shop.test', full_name: 'Gil Github', email_verified: true, providers: ['github'], created_at: '2026-12-21T10:00:00Z' },
      ] });
    }
    if (path === '/admin/users' && method === 'GET') {
      return route.fulfill({ json: [{ id: 'u2', email: 'tess@shop.test', full_name: 'Tess Tester', role: 'Tester', is_active: true, created_at: '2026-12-01T10:00:00Z' }] });
    }
    if (path.startsWith('/admin/users') || path === `/projects/${PROJECT}/users`) return route.fulfill({ json: { status: 'success', user_id: 'u3' } });
    if (path === '/admin/audit-logs') {
      return route.fulfill({
        json: [{
          id: 'l1', user_email: 'a@b.c', project_id: PROJECT, action: 'UPDATE', module: 'USER',
          field_changes: { is_active: { old: true, new: false } }, timestamp: '2026-12-07T10:00:00Z',
        }],
      });
    }
    if (path === '/admin/reset-demo-data') return route.fulfill({ json: { detail: 'done' } });
    return route.fulfill({ status: 404, json: { detail: `No answer for ${method} ${path}` } });
  });
  return { writes, reads };
}

// The first visit of a page compiles it on the dev server, which is slow when tests run side by side.
test.describe.configure({ timeout: 90_000 });

const choose = async (page: Page, label: string, option: string) => {
  await page.getByRole('combobox', { name: label, exact: true }).click();
  await page.getByRole('option', { name: option, exact: true }).click();
};

test.describe('token utilization', () => {
  test('numbers, filters from a row and the address, the call log, and export', async ({ page }) => {
    test.setTimeout(90_000);
    const { reads } = await fakeBackend(page);
    await page.goto('/token-utilization');
    await expect(page.getByText('$12.50').first()).toBeVisible({ timeout: 30_000 }); // the first load hydrates slowly on the dev server
    await expect(page.getByText('▲ 25% vs prior period')).toBeVisible();
    await expect(page.getByText('1 model has no price')).toBeVisible();

    // A name in the breakdown filters every request by it.
    await page.getByRole('button', { name: /^Scenario Agent ?: filter by this agent$/ }).click();
    await expect(page.getByRole('button', { name: 'Remove the filter Agent: Scenario Agent' })).toBeVisible();
    await expect.poll(() => reads.some((read) => read.startsWith('/token-usage/summary') && read.includes('agent=scenario_agent'))).toBe(true);
    await page.getByRole('button', { name: 'Clear filters' }).click();
    await expect(page.getByRole('button', { name: /^Remove the filter/ })).toBeHidden();

    // The project is in the address.
    await page.goto(`/token-utilization?project=${PROJECT}`);
    await expect(page.getByRole('button', { name: 'Remove the filter Project: Shop' })).toBeVisible();
    await expect.poll(() => reads.some((read) => read.startsWith('/token-usage/calls') && read.includes(`project_id=${PROJECT}`))).toBe(true);

    // The cost of the week and the month shows whatever the range is.
    await expect(page.getByText('This week')).toBeVisible();
    await expect(page.getByText('$3.33')).toBeVisible();
    await expect(page.getByText('$6.66')).toBeVisible();

    // The interval can be monthly, and "Automatic" is gone.
    await page.getByRole('combobox', { name: 'Interval' }).click();
    await expect(page.getByRole('option')).toHaveText(['Hourly', 'Daily', 'Weekly', 'Monthly']);
    await page.getByRole('option', { name: 'Monthly' }).click();
    await expect.poll(() => reads.some((read) => read.startsWith('/token-usage/timeseries') && read.includes('bucket=month'))).toBe(true);

    // The range is remembered after a reload, but "Today" is not, because it hides the earlier days.
    const range = (name: string) => page.getByRole('group', { name: 'Date range' }).getByRole('button', { name });
    await range('90 days').click();
    await range('Today').click();
    await expect(range('Today')).toHaveAttribute('aria-pressed', 'true');
    await page.reload();
    await expect(range('90 days')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByRole('combobox', { name: 'Interval' })).toContainText('Monthly');

    // A call opens its details.
    await page.getByRole('button', { name: /details/ }).last().click();
    await expect(page.getByText('Timeout')).toBeVisible();
    await expect(page.getByText(/input \+ \$0\.10 output \(litellm\)/).first()).toBeVisible();

    const download = page.waitForEvent('download');
    await page.getByRole('button', { name: 'Export CSV' }).click();
    expect((await download).suggestedFilename()).toMatch(/^token-usage-\d{4}-\d{2}-\d{2}\.csv$/);
  });

  test('the budget and the prices save on top of the current settings', async ({ page }) => {
    const { writes } = await fakeBackend(page);
    await page.goto('/token-utilization');
    await expect(page.getByText('No budget set')).toBeVisible({ timeout: 30_000 });
    await page.getByRole('button', { name: 'Edit' }).click();
    await page.getByLabel('Monthly budget (USD)').fill('-5');
    await page.getByRole('button', { name: 'Save budget' }).click();
    await expect(page.getByText('Budget must be 0 or more, and the alert threshold between 0 and 100.')).toBeVisible();
    await page.getByLabel('Monthly budget (USD)').fill('100');
    await page.getByRole('button', { name: 'Save budget' }).click();
    await expect(page.getByText('On track')).toBeVisible();
    expect(writes).toContainEqual({
      method: 'PUT', path: '/token-usage/settings',
      body: { monthly_budget_usd: 100, alert_threshold_pct: 80, pricing_overrides: { kept: { input_per_1m: 1, output_per_1m: 2 } } },
    });

    await page.getByRole('button', { name: 'Model pricing' }).click();
    await page.getByLabel('Input price of llama, USD per 1M tokens').fill('0.5');
    await page.getByRole('button', { name: 'Save prices' }).click();
    await expect(page.getByText('Prices saved')).toBeVisible();
    expect(writes.at(-1)?.body).toMatchObject({
      monthly_budget_usd: 100,
      pricing_overrides: { llama: { input_per_1m: 0.5, output_per_1m: 0.2 }, kept: { input_per_1m: 1, output_per_1m: 2 } },
    });
  });

  test('a role that can only read sees no budget or price controls', async ({ page }) => {
    await fakeBackend(page, { role: 'Project Manager', permissions: ['TokenUsage.view', 'Settings.view'] });
    await page.goto('/token-utilization');
    await expect(page.getByText('No budget set')).toBeVisible({ timeout: 30_000 });
    await expect(page.getByRole('button', { name: 'Edit' })).toBeHidden();
    await page.getByRole('button', { name: 'Model pricing' }).click();
    await expect(page.getByText('groq/llama')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Save prices' })).toBeHidden();
    await expect(page.getByRole('spinbutton')).toHaveCount(0);
  });
});

test('LangSmith shows the model and the calls per agent, for Superadmin only', async ({ page }) => {
  await fakeBackend(page);
  await page.goto(`/projects/${PROJECT}/langsmith`);
  await expect(page.getByText('groq / llama')).toBeVisible();
  await expect(page.getByRole('cell', { name: 'Scenario Agent' })).toBeVisible();
  await expect(page.getByRole('cell', { name: '9.6 s' })).toBeVisible();

  await page.context().clearCookies();
  await fakeBackend(page, { role: 'Tester', permissions: ['Executions.view'] });
  await page.goto(`/projects/${PROJECT}/langsmith`);
  await expect(page.getByText('This page is for the role Superadmin.')).toBeVisible();
});

test.describe('master settings', () => {
  test('general settings save, and send the RAGFlow key only when typed', async ({ page }) => {
    const { writes } = await fakeBackend(page);
    await page.goto('/settings');
    // The redirect comes inside the streamed page, so the browser follows it a moment later.
    await expect(page).toHaveURL(/\/settings\/general$/, { timeout: 15_000 });
    await expect(page.getByLabel('Model name')).toHaveValue('llama');
    await expect(page.getByLabel('RAGFlow API key')).toHaveAttribute('placeholder', 'Key is set');
    await expect(page.getByText('Cooldown after 429')).toBeVisible();

    await page.getByLabel('Temperature (0.0 to 1.0)').fill('2');
    await page.getByRole('button', { name: 'Save settings' }).click();
    await expect(page.getByText('Temperature must be from 0 to 1.')).toBeVisible();
    await page.getByLabel('Temperature (0.0 to 1.0)').fill('0.4');
    await choose(page, 'Browser', 'Firefox');
    await page.getByRole('button', { name: 'Save settings' }).click();
    await expect(page.getByText('Settings saved')).toBeVisible();
    const sent = writes.find(({ path }) => path === '/settings')?.body as any;
    expect(sent.llm).toMatchObject({ temperature: 0.4, api_key: null });
    expect(sent.browser.type).toBe('firefox');
    expect(sent.rag).not.toHaveProperty('ragflow_api_key');
    expect(sent.jira.resolved_statuses).toEqual(['Done']);

    await page.getByLabel('RAGFlow API key').fill('new-key');
    await page.getByRole('button', { name: 'Save settings' }).click();
    await expect.poll(() => (writes.at(-1)?.body as any)?.rag?.ragflow_api_key).toBe('new-key');
  });

  test('a role sees only the tabs it may read, and no save button without Settings.edit', async ({ page }) => {
    await fakeBackend(page, { role: 'Project Manager', permissions: ['Settings.view', 'TokenUsage.view'] });
    await page.goto('/settings/general');
    const tabs = page.getByRole('navigation', { name: 'Settings sections' }).getByRole('link');
    await expect(tabs).toHaveText(['General Settings', 'External Tools', 'Project Settings', 'Audit Logs']);
    await expect(page.getByLabel('Model name')).toBeDisabled();
    await expect(page.getByRole('button', { name: 'Save settings' })).toBeHidden();
    await page.goto('/settings/users');
    await expect(page.getByText('This section needs the permission Users.view.')).toBeVisible();
    await page.goto('/settings/external-tools');
    await expect(page.getByText('Adio Integration')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Delete Adio Integration' })).toBeHidden();
  });

  test('access rights: the grid of a role saves exactly its ticks', async ({ page }) => {
    const { writes } = await fakeBackend(page);
    await page.goto('/settings/rbac');
    await choose(page, 'Role', 'Tester');
    await expect(page.getByRole('checkbox', { name: 'Dashboard view' })).toBeChecked();
    await expect(page.getByRole('checkbox', { name: 'Knowledge create' })).not.toBeChecked();
    await page.getByRole('checkbox', { name: 'Executions view' }).click();
    await page.getByRole('button', { name: 'Save permissions' }).click();
    await expect(page.getByText('Permissions of Tester saved')).toBeVisible();
    expect(writes).toContainEqual({ method: 'POST', path: '/admin/permissions', body: { role_id: 'r-tester', permission_ids: ['p1', 'p2'] } });
  });

  test('users: approve and reject sign up requests, turn off, reset a password, and map to a project', async ({ page }) => {
    test.setTimeout(60_000);
    const { writes } = await fakeBackend(page);
    await page.goto('/settings/users');
    await expect(page.getByText('2 waiting')).toBeVisible();

    await page.getByRole('button', { name: 'Approve pat@shop.test' }).click();
    const approve = page.getByRole('dialog', { name: 'Approve Pat Pending' });
    await approve.getByRole('button', { name: 'Approve' }).click();
    await expect(page.getByText('pat@shop.test approved as Stakeholder. They get an email.')).toBeVisible();
    expect(writes).toContainEqual({ method: 'POST', path: '/admin/users/u5/approve', body: { role: 'Stakeholder' } });

    await page.getByRole('button', { name: 'Reject gil@shop.test' }).click();
    await page.getByRole('alertdialog').getByRole('button', { name: 'Reject' }).click();
    await expect(page.getByText('Request of gil@shop.test rejected. They get an email.')).toBeVisible();
    expect(writes).toContainEqual({ method: 'POST', path: '/admin/users/u6/reject', body: null });

    await page.getByRole('checkbox', { name: /Tess Tester/ }).click();
    await expect.poll(() => writes.some(({ path, body }) => path === '/admin/users/u2/status' && (body as any).is_active === false)).toBe(true);

    await page.getByRole('button', { name: 'Reset the password of Tess Tester' }).click();
    await page.getByLabel('New password').fill('fresh-2');
    await page.getByRole('dialog', { name: 'Reset password' }).getByRole('button', { name: 'Reset password' }).click();
    await expect(page.getByText('Password of Tess Tester reset')).toBeVisible();
    expect(writes).toContainEqual({ method: 'PUT', path: '/admin/users/u2/password', body: { password: 'fresh-2' } });

    await page.getByRole('button', { name: 'Give Tess Tester a role in a project' }).click();
    await choose(page, 'Project', 'Shop');
    await choose(page, 'Role in the project', 'Tester');
    await page.getByRole('button', { name: 'Assign role' }).click();
    await expect(page.getByText('Tess Tester now has a role in Shop')).toBeVisible();
    expect(writes).toContainEqual({ method: 'POST', path: `/projects/${PROJECT}/users`, body: { user_id: 'u2', role_id: 'r-tester' } });
  });

  test('external tools: a preset fills the form, save and delete', async ({ page }) => {
    const { writes } = await fakeBackend(page);
    await page.goto('/settings/external-tools');
    await choose(page, 'Tool', 'LangSmith');
    await expect(page.getByLabel('Tool name')).toHaveValue('LangSmith Tracing');
    await expect(page.getByLabel('API URL')).toHaveValue('https://api.smith.langchain.com');
    await page.getByRole('button', { name: 'Save tool' }).click();
    await expect(page.getByText('API key is required.')).toBeVisible();
    await page.getByLabel('API key').fill('ls-key');
    await page.getByRole('button', { name: 'Save tool' }).click();
    await expect(page.getByText('LangSmith Tracing saved')).toBeVisible();
    expect(writes).toContainEqual({
      method: 'POST', path: '/external-tools',
      body: { tool_type: 'langsmith', tool_name: 'LangSmith Tracing', api_key: 'ls-key', api_url: 'https://api.smith.langchain.com', description: '' },
    });

    await page.getByRole('button', { name: 'Delete Adio Integration' }).click();
    await page.getByRole('alertdialog').getByRole('button', { name: 'Delete' }).click();
    await expect(page.getByText('Adio Integration deleted')).toBeVisible();
    await expect(page.getByText('Old one')).toBeHidden();
  });

  test('project settings save the target, switches, and masks of the project in the address', async ({ page }) => {
    const { writes } = await fakeBackend(page);
    await page.goto(`/settings/project?project=${PROJECT}`);
    await expect(page.getByLabel('Target application base URL')).toHaveValue('https://shop.test');
    await expect(page.getByLabel('Password')).toHaveValue('');
    await page.getByLabel('Target application base URL').fill('https://staging.shop.test');
    await page.getByRole('checkbox', { name: 'Self healing' }).click();
    await page.getByLabel('Mask selectors').fill(Array.from({ length: 21 }, (_, i) => `.m${i}`).join('\n'));
    await page.getByRole('button', { name: 'Save project settings' }).click();
    await expect(page.getByText('Use at most 20 mask selectors.')).toBeVisible();
    await page.getByLabel('Mask selectors').fill('.clock');
    await page.getByRole('button', { name: 'Save project settings' }).click();
    await expect(page.getByText('Settings of Shop saved')).toBeVisible();
    expect(writes.find(({ path }) => path === `/projects/${PROJECT}`)?.body).toMatchObject({
      target_url: 'https://staging.shop.test', target_username: 'ada', target_password: '', self_healing_enabled: false,
      bug_auto_submit_min_confidence: 0.85, visual_mask_selectors: ['.clock'],
    });
  });

  test('reading pages with TinyFish needs a key on the server, and is saved when switched on', async ({ page }) => {
    const { writes } = await fakeBackend(page);
    await page.goto(`/settings/project?project=${PROJECT}`);
    const readerSwitch = page.getByRole('checkbox', { name: 'Read public pages with TinyFish' });
    await expect(readerSwitch).toBeDisabled();
    await expect(page.getByText('Not available: no TinyFish key is set on the server.')).toBeVisible();

    await page.route(`**/projects/${PROJECT}`, async (route) => {
      if (route.request().method() !== 'GET' || !route.request().url().includes('/api/')) return route.fallback();
      return route.fulfill({
        json: {
          id: PROJECT, name: 'Shop', description: '', line_of_business: 'general', framework: 'playwright', created_at: '2026-12-01T10:00:00Z',
          target_url: 'https://shop.test', target_username: 'ada', is_safe_test_environment: false, self_healing_enabled: true,
          site_reader_enabled: false, site_reader_available: true,
        },
      });
    });
    await page.reload();
    await expect(readerSwitch).toBeEnabled();
    await expect(readerSwitch).not.toBeChecked();
    await readerSwitch.click();
    await page.getByRole('button', { name: 'Save project settings' }).click();
    await expect(page.getByText('Settings of Shop saved')).toBeVisible();
    expect(writes.find(({ path }) => path === `/projects/${PROJECT}`)?.body).toMatchObject({ site_reader_enabled: true });
  });

  test('a project is deleted only after its name is typed, and is then gone from the list', async ({ page }) => {
    const { writes, reads } = await fakeBackend(page);
    await page.goto(`/settings/project?project=${PROJECT}`);
    await page.getByRole('button', { name: 'Delete project' }).click();
    const dialog = page.getByRole('alertdialog', { name: 'Delete Shop?' });
    const confirm = dialog.getByRole('button', { name: 'Delete project' });
    await expect(confirm).toBeDisabled();
    const { violations } = await new AxeBuilder({ page }).include('[role="alertdialog"]').analyze();
    expect(violations.map(({ id }) => id)).toEqual([]);
    await dialog.getByLabel('Type the project name to confirm').fill('Shop');
    await dialog.getByRole('button', { name: 'Cancel' }).click();
    await expect(dialog).toBeHidden();
    expect(writes).toEqual([]);

    // The name has to be typed again after a cancel.
    await page.getByRole('button', { name: 'Delete project' }).click();
    await expect(confirm).toBeDisabled();
    await dialog.getByLabel('Type the project name to confirm').fill('Shop');
    const readsBefore = reads.length;
    await confirm.click();
    await expect(page.getByText('Shop deleted')).toBeVisible();
    await expect(page).toHaveURL(/\/settings\/project$/);
    await expect(page.getByRole('heading', { name: 'Choose a project first' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Delete project' })).toBeHidden();
    expect(writes).toEqual([{ method: 'DELETE', path: `/projects/${PROJECT}`, body: null }]);
    expect(reads.slice(readsBefore).filter((read) => read.startsWith(`/projects/${PROJECT}`))).toEqual([]);
  });

  test('without Projects.delete there is no delete section', async ({ page }) => {
    await fakeBackend(page, { role: 'Project Manager', permissions: ['Settings.view', 'Projects.edit'] });
    await page.goto(`/settings/project?project=${PROJECT}`);
    await expect(page.getByRole('button', { name: 'Save project settings' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Delete project' })).toBeHidden();
  });

  test('audit logs list the latest changes, and the demo reset asks first', async ({ page }) => {
    const { writes } = await fakeBackend(page);
    await page.goto('/settings/audit');
    await expect(page.getByRole('cell', { name: 'Shop' })).toBeVisible();
    await expect(page.getByText('{"is_active":{"old":true,"new":false}}')).toBeVisible();

    await page.goto('/settings/admin');
    await page.getByRole('button', { name: 'Reset demo data' }).click();
    await page.getByRole('alertdialog').getByRole('button', { name: 'Reset demo data' }).click();
    await expect(page.getByText('Demo data reset')).toBeVisible();
    expect(writes).toContainEqual({ method: 'POST', path: '/admin/reset-demo-data', body: null });
    await expect(page).not.toHaveURL(/\/settings/);
  });
});

for (const theme of ['dark', 'light']) {
  for (const [name, address] of [['token utilization', '/token-utilization'], ['settings', '/settings/general'], ['users', '/settings/users']]) {
    test(`${name} works at 1024 px and passes the accessibility check, ${theme} theme (AC-21)`, async ({ page }) => {
      test.setTimeout(90_000);
      await page.setViewportSize({ width: 1024, height: 800 });
      await page.addInitScript((value) => localStorage.setItem('theme', value), theme);
      await fakeBackend(page);
      await page.goto(address);
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
      await expect(page.getByText(/\$12\.50|Model name|Tess Tester/).first()).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
      const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
      expect(violations.map(({ id, nodes }) => [id, nodes.map(({ html }) => html)])).toEqual([]);
    });
  }
}
