import { type Page, expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

// Object repository, Documents, and Jira traceability (spec 0014, task 9: AC-10, AC-11, AC-16, AC-21).
// Needs only the app. FastAPI is made up here.
const PROJECT = '44444444-4444-4444-8444-444444444444';
const EVERYTHING = ['ObjectRepository.view', 'Knowledge.view', 'Knowledge.create', 'Knowledge.delete', 'TestCases.view'];
const at = (view: string) => `/projects/${PROJECT}/${view}`;

const objectPage = (id: string, name: string, counts = {}, score: object | null = null) => ({
  id, project_id: PROJECT, name, url_pattern: `/${name}`, last_scanned_at: null, created_at: '2026-12-01T10:00:00Z', updated_at: '2026-12-01T10:00:00Z',
  counts: { healthy: 0, needs_review: 0, broken: 0, missing: 0, ...counts }, score: score ?? { percent: null, successes: 0, lookups: 0 },
});
const heal = (change = {}) => ({
  id: 'heal-1', element_id: 'el-2', key: 'cart.checkout', status: 'suggested', method: 'llm', confidence: 0.82,
  old_locators: [{ strategy: 'css', value: '#buy', options: {} }], new_locators: [{ strategy: 'role', value: 'button', options: { name: 'Checkout' } }],
  reason: 'The id changed', evidence_source: 'run', execution_id: null, test_case_id: null, created_at: '2026-12-05T09:00:00Z', decided_by: null, decided_at: null,
  ...change,
});
const element = (id: string, page_id: string, key: string, health: string, change = {}) => ({
  id, page_id, key, name: key.split('.')[1], element_type: 'button', description: null, health, manually_edited: false,
  last_used_at: null, last_execution_id: null, last_locator_index: null, failure_count: 0, consecutive_failed_runs: 0,
  created_at: '2026-12-01T10:00:00Z', updated_at: '2026-12-01T10:00:00Z',
  locators: [{ id: `${id}-l0`, position: 0, strategy: 'css', value: `#${id}`, options: {}, success_count: 3, failure_count: 0, last_succeeded_at: null }],
  latest_heal: null, ...change,
});
const doc = (id: string, name: string, embedding_status: string, error: string | null = null) => ({
  id, project_id: PROJECT, filename: name, original_filename: name, mime_type: 'application/pdf', size: 2048,
  uploaded_at: '2026-12-04T10:00:00Z', embedding_status, error,
});
const requirement = (id: string, title: string) => ({
  id, title, requirement_id: id.toUpperCase(), requirement_title: title, description: '', uploaded_at: '2026-12-01T10:00:00Z',
  priority: 'high', business_domain: 'general', jira_issue_key: null, jira_issue_url: null, release_id: null,
});
const scenario = (id: string, requirement_id: string, change = {}) => ({
  id, requirement_id, scenario_ref_id: id, scenario_name: `Scenario ${id}`, description: '', priority: 'medium', path_type: 'happy_path',
  confidence: 0.9, approved: true, rejected: false, reviewer: null, approved_at: null, jira_issue_key: null, jira_issue_url: null,
  jira_sync_status: null, last_jira_sync_status: null, ...change,
});

interface Fake {
  permissions?: string[];
  /** The object repository actions of the role. */
  actions?: string[];
}

async function fakeBackend(page: Page, { permissions = EVERYTHING, actions = ['view', 'create', 'edit', 'delete'] }: Fake = {}) {
  const writes: { method: string; path: string; body: unknown }[] = [];
  let scanPolls = 0;
  let documents = [doc('d1', 'guide.pdf', 'completed'), doc('d2', 'specs.pdf', 'failed', 'Could not read the PDF')];
  let cartElements = [
    element('el-1', 'pg-cart', 'cart.total', 'broken'),
    element('el-2', 'pg-cart', 'cart.checkout', 'healthy', { latest_heal: heal() }),
  ];

  await page.context().addCookies([{ name: 'agentic_access', value: 'made-up', url: 'http://localhost' }]);
  await page.route('**/api/backend-status', (route) => route.fulfill({ json: { reachable: true } }));
  await page.route('**/api/status?*', (route) => route.fulfill({ json: { executions: [], queue: [], current: null, busy: false, workspaceIds: [] } }));
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request();
    const method = request.method();
    const path = new URL(request.url()).pathname.replace('/api/v1', '');
    const isJson = (request.headers()['content-type'] ?? '').includes('json');
    const body = method === 'GET' ? null : isJson ? request.postDataJSON() : request.postData();
    if (method !== 'GET' && !path.startsWith('/auth')) writes.push({ method, path, body });

    if (path === '/auth/me') return route.fulfill({ json: { id: 'u1', email: 'a@b.c', full_name: 'Ada Tester', role: 'Tester', permissions } });
    if (path === '/auth/authorize') return route.fulfill({ json: { project_id: PROJECT } });
    const project = {
      id: PROJECT, name: 'Shop', description: '', line_of_business: 'general', framework: 'playwright', created_at: '2026-12-01T10:00:00Z',
      target_url: null, is_safe_test_environment: false, golden_dataset: null, self_healing_enabled: true,
    };
    if (path === '/projects') return route.fulfill({ json: [project] });
    if (path === `/projects/${PROJECT}`) return route.fulfill({ json: project });
    if (path.endsWith('/releases')) return route.fulfill({ json: [] });

    // Object repository
    const repo = `/projects/${PROJECT}/object-repository`;
    if (path === `${repo}/permissions`) return route.fulfill({ json: { actions } });
    if (path === `${repo}/pages` && method === 'GET') {
      return route.fulfill({
        json: {
          pages: [
            objectPage('pg-home', 'home', { healthy: 3 }, { percent: 95, successes: 19, lookups: 20 }),
            objectPage('pg-cart', 'cart', { broken: 1, healthy: 1 }, { percent: 60, successes: 3, lookups: 5 }),
          ],
          total: 2,
        },
      });
    }
    if (path === `${repo}/pages` && method === 'POST') return route.fulfill({ status: 201, json: objectPage('pg-new', (body as any).name) });
    if (path === `${repo}/pages/pg-home/elements`) return route.fulfill({ json: { elements: [element('el-h', 'pg-home', 'home.logo', 'healthy')], total: 1 } });
    if (path === `${repo}/pages/pg-cart/elements`) return route.fulfill({ json: { elements: cartElements, total: cartElements.length } });
    if (path === `${repo}/elements/el-1` && method === 'PATCH') {
      cartElements = [element('el-1', 'pg-cart', `cart.${(body as any).name}`, 'healthy', { updated_at: '2026-12-05T12:00:00Z' }), cartElements[1]];
      return route.fulfill({ json: { element: cartElements[0], scripts_rewritten: 2 } });
    }
    if (path === `${repo}/elements/el-1` && method === 'DELETE') return route.fulfill({ json: { referencing_test_cases: 1 } });
    if (path === `${repo}/heals/heal-1/accept`) {
      cartElements = [cartElements[0], element('el-2', 'pg-cart', 'cart.checkout', 'healthy', { latest_heal: heal({ status: 'accepted' }), updated_at: '2026-12-05T12:00:00Z' })];
      return route.fulfill({ json: { heal: heal({ status: 'accepted' }), element: cartElements[1] } });
    }
    if (path === `${repo}/heals`) {
      const status = new URL(request.url()).searchParams.get('status');
      return route.fulfill({ json: status === 'suggested' ? [heal()] : [heal({ id: 'heal-0', status: 'applied', key: 'home.logo', element_id: 'el-h' })] });
    }
    if (path === `${repo}/scan`) return route.fulfill({ status: 202, json: { scan_id: 'scan-1' } });
    if (path === `${repo}/scan/scan-1`) {
      scanPolls += 1;
      const done = scanPolls > 1;
      return route.fulfill({ json: { scan_id: 'scan-1', status: done ? 'succeeded' : 'running', pages_scanned: 4, added: 2, updated: 1, marked_missing: 0, error: null } });
    }

    // Documents
    if (path === `/projects/${PROJECT}/documents`) return route.fulfill({ json: documents });
    if (path === `/projects/${PROJECT}/documents/upload`) {
      if (String(body).includes('filename="notes.exe"')) return route.fulfill({ status: 415, json: { detail: 'File type .exe is not allowed' } });
      documents = [...documents, doc('d3', 'manual.pdf', 'processing')];
      return route.fulfill({ status: 201, json: documents[2] });
    }
    if (path === `/projects/${PROJECT}/documents/d1`) {
      documents = documents.filter(({ id }) => id !== 'd1');
      return route.fulfill({ json: { detail: 'Document deleted successfully' } });
    }

    // Jira traceability
    if (path.endsWith('/requirements')) return route.fulfill({ json: [requirement('req-1', 'Login'), requirement('req-2', 'Checkout')] });
    if (path === `/projects/${PROJECT}/scenarios`) {
      return route.fulfill({
        json: [
          scenario('s1', 'req-1', { jira_issue_key: 'SHOP-1', jira_issue_url: 'https://jira.example.test/browse/SHOP-1', last_jira_sync_status: 'success' }),
          scenario('s2', 'req-1', { jira_sync_status: 'sync_failed' }),
          scenario('s3', 'req-1', { jira_issue_key: 'SHOP-3', jira_issue_url: 'javascript:alert(1)', jira_sync_status: 'in_progress' }),
          scenario('s4', 'req-2'),
        ],
      });
    }
    return route.fulfill({ status: 404, json: { detail: `No answer for ${method} ${path}` } });
  });
  return { writes };
}

test.describe('object repository', () => {
  test('pages, elements, health filter, and the shortcuts', async ({ page }) => {
    await fakeBackend(page);
    await page.goto(at('object-repository'));
    await expect(page.getByRole('button', { name: /^home/ })).toHaveAttribute('aria-current', 'true');
    await expect(page.getByText('95% detected').first()).toBeVisible();
    await expect(page.getByText('1 broken').first()).toBeVisible();
    await expect(page.getByText('home.logo', { exact: true })).toBeVisible();

    // Review goes to the broken page, filtered to its broken elements.
    await expect(page.getByText('1 broken, 0 needing review, and 1 self healing suggestion waiting across all pages.')).toBeVisible();
    await page.getByRole('button', { name: 'Review', exact: true }).click();
    await expect(page).toHaveURL(/\?page=pg-cart/);
    await expect(page.getByRole('button', { name: 'Broken (1)' })).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByText('cart.total', { exact: true })).toBeVisible();
    await expect(page.getByText('cart.checkout', { exact: true })).toBeHidden();
    await page.getByRole('button', { name: 'All (2)' }).click();
    await expect(page.getByText('cart.checkout', { exact: true })).toBeVisible();

    // The healed card names the latest applied heal.
    await expect(page.getByText(/1 element healed automatically\. Latest: home\.logo/)).toBeVisible();

    // A reload keeps the page.
    await page.reload();
    await expect(page.getByRole('button', { name: /^cart/ })).toHaveAttribute('aria-current', 'true');

    // Search and expand.
    await page.getByRole('searchbox', { name: 'Search elements' }).fill('#el-1');
    await expect(page.getByText('cart.checkout', { exact: true })).toBeHidden();
    await page.getByRole('searchbox', { name: 'Search elements' }).fill('');
    await page.getByRole('button', { name: 'Show the details of cart.checkout' }).click();
    await expect(page.getByText('Waiting for review')).toBeVisible();
    await expect(page.getByText('The id changed')).toBeVisible();
  });

  test('scan, add a page, edit and rename an element, accept a heal, delete', async ({ page }) => {
    test.setTimeout(90_000); // one long flow
    const { writes } = await fakeBackend(page);
    await page.goto(at('object-repository?page=pg-cart'));
    await expect(page.getByText('cart.total', { exact: true })).toBeVisible();

    await page.getByRole('button', { name: 'Scan now' }).click();
    await expect(page.getByText('Scan finished: 4 pages, 2 added, 1 updated, 0 marked missing.')).toBeVisible();

    await page.getByRole('button', { name: 'Add a page' }).click();
    await page.getByLabel('Name').fill('Bad Name');
    await page.getByRole('button', { name: 'Add page', exact: true }).click();
    await expect(page.getByText('Use lowercase letters, numbers and underscores, starting with a letter.')).toBeVisible();
    await page.getByLabel('Name').fill('orders');
    await page.getByLabel('URL pattern').fill('/orders/*');
    await page.getByRole('button', { name: 'Add page', exact: true }).click();
    await expect(page.getByText('Added orders')).toBeVisible();
    expect(writes).toContainEqual({ method: 'POST', path: `/projects/${PROJECT}/object-repository/pages`, body: { name: 'orders', url_pattern: '/orders/*' } });

    await page.goto(at('object-repository?page=pg-cart'));
    await page.getByRole('button', { name: 'Edit cart.total' }).click();
    const dialog = page.getByRole('dialog', { name: 'Edit element' });
    await expect(dialog.getByText('Renaming rewrites every script that uses this key.')).toBeVisible();
    await dialog.getByLabel('Name').fill('grand_total');
    await expect(dialog.getByText('cart.grand_total')).toBeVisible();
    await dialog.getByRole('button', { name: 'Add locator option' }).click();
    await dialog.getByRole('textbox', { name: 'Option 1 value' }).fill('Total');
    await dialog.getByRole('button', { name: 'Move Option 1 up' }).click();
    await dialog.getByRole('button', { name: 'Save changes' }).click();
    await expect(page.getByText('Saved. 2 test case scripts now use the new key.')).toBeVisible();
    const saved = writes.find(({ method }) => method === 'PATCH');
    expect(saved?.body).toEqual({
      name: 'grand_total', element_type: 'button', description: null,
      locators: [{ strategy: 'css', value: 'Total', options: {} }, { strategy: 'css', value: '#el-1', options: {} }],
    });

    await page.getByRole('button', { name: 'Edit cart.checkout' }).click();
    const healDialog = page.getByRole('dialog', { name: 'Edit element' });
    await healDialog.getByRole('button', { name: 'Accept' }).click();
    await expect(page.getByText('Accepted the suggestion for cart.checkout')).toBeVisible();
    await expect(healDialog.getByRole('button', { name: 'Revert' })).toBeVisible();
    await healDialog.getByRole('button', { name: 'Cancel' }).click();

    await page.getByRole('button', { name: 'Delete cart.grand_total' }).click();
    await page.getByRole('alertdialog').getByRole('button', { name: 'Delete element' }).click();
    await expect(page.getByText('Deleted cart.grand_total. 1 test case script still reference it.')).toBeVisible();
  });

  test('a view only role sees no scan, add, edit, or delete (AC-10)', async ({ page }) => {
    await fakeBackend(page, { actions: ['view'] });
    await page.goto(at('object-repository?page=pg-cart'));
    await expect(page.getByText('cart.total', { exact: true })).toBeVisible();
    for (const name of ['Scan now', 'Add a page', 'Add element', 'Edit cart.total', 'Delete cart.total', 'Delete page cart']) {
      await expect(page.getByRole('button', { name })).toHaveCount(0);
    }
  });
});

test.describe('documents', () => {
  test('list, upload with a refused type, upload, and delete', async ({ page }) => {
    await fakeBackend(page);
    await page.goto(at('documents'));
    await expect(page.getByRole('cell', { name: 'guide.pdf', exact: true })).toBeVisible();
    await expect(page.getByText('Indexed', { exact: true })).toBeVisible();
    await expect(page.getByText('Could not read the PDF')).toBeVisible();
    await expect(page.getByText('2 KB').first()).toBeVisible();

    const picker = page.getByLabel('Knowledge document');
    await picker.setInputFiles({ name: 'notes.exe', mimeType: 'application/octet-stream', buffer: Buffer.from('x') });
    await expect(page.getByRole('status').filter({ hasText: 'Upload failed: File type .exe is not allowed' })).toBeVisible();
    await picker.setInputFiles({ name: 'manual.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4') });
    await expect(page.getByText('manual.pdf uploaded. Indexing runs in the background.')).toBeVisible();
    await expect(page.getByText('Indexing…', { exact: true })).toBeVisible();

    await page.getByRole('button', { name: 'Delete guide.pdf' }).click();
    await page.getByRole('alertdialog').getByRole('button', { name: 'Delete' }).click();
    await expect(page.getByRole('cell', { name: 'guide.pdf', exact: true })).toHaveCount(0);
  });

  test('a role without upload and delete rights sees neither (AC-10)', async ({ page }) => {
    await fakeBackend(page, { permissions: ['Knowledge.view'] });
    await page.goto(at('documents'));
    await expect(page.getByRole('cell', { name: 'guide.pdf', exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Choose a file' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Delete guide.pdf' })).toHaveCount(0);
  });
});

test('Jira traceability shows each scenario with its issue and status', async ({ page }) => {
  await fakeBackend(page);
  await page.goto(at('jira-traceability'));
  const cards = page.getByRole('list', { name: 'Scenarios and their Jira issues' }).getByRole('listitem');
  await expect(cards).toHaveCount(3);
  await expect(page.getByRole('link', { name: /SHOP-1/ })).toHaveAttribute('href', 'https://jira.example.test/browse/SHOP-1');
  await expect(cards.filter({ hasText: 'Scenario s1' }).getByText('Done')).toBeVisible();
  await expect(cards.filter({ hasText: 'Scenario s2' }).getByText('Not Linkable')).toBeVisible();
  await expect(cards.filter({ hasText: 'Scenario s2' }).getByText('Sync Failed')).toBeVisible();
  // A link that is not http or https is shown as text.
  await expect(cards.filter({ hasText: 'Scenario s3' }).getByRole('link')).toHaveCount(0);
  await expect(cards.filter({ hasText: 'Scenario s3' }).getByText('In Progress')).toBeVisible();

  await page.getByRole('combobox', { name: /^Requirement:/ }).click();
  await page.getByRole('option', { name: /Checkout/ }).click();
  await expect(page).toHaveURL(/requirement=req-2/);
  await expect(cards).toHaveCount(1);
  await expect(cards.getByText('Pending')).toBeVisible();
});

for (const theme of ['dark', 'light']) {
  test(`the task 9 pages work at 1024 px and pass the accessibility check, ${theme} theme (AC-21)`, async ({ page }) => {
    test.setTimeout(90_000);
    await page.setViewportSize({ width: 1024, height: 800 });
    await page.addInitScript((value) => localStorage.setItem('theme', value), theme);
    await fakeBackend(page);
    const pages = [['object-repository?page=pg-cart', 'cart.total'], ['documents', 'guide.pdf'], ['jira-traceability', 'Scenario s1']];
    for (const [view, ready] of pages) {
      await page.goto(at(view));
      await expect(page.getByText(ready).first()).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
      const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
      expect(violations.map(({ id, nodes }) => [view, id, nodes.map(({ html }) => html)])).toEqual([]);
    }
  });
}
