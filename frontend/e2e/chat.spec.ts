import { type Page, expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

// The chat panel in the shell (spec 0014, task 12: AC-17, with the rules of spec 0005).
// Needs only the app. FastAPI is made up here.
const PROJECT = '55555555-5555-4555-8555-555555555555';
const at = (view: string) => `/projects/${PROJECT}/${view}`;
const PERMISSIONS = ['Dashboard.view', 'Requirements.view', 'Scenarios.view', 'Scenarios.edit', 'TestCases.view'];

const requirement = (id: string, title: string) => ({
  id, title, requirement_id: id.toUpperCase(), requirement_title: title, description: '', uploaded_at: '2026-12-01T10:00:00Z',
  priority: 'high', business_domain: 'general', jira_issue_key: null, jira_issue_url: null, release_id: null,
});
const scenario = (id: string, requirement_id: string, name: string) => ({
  id, requirement_id, scenario_ref_id: id, scenario_name: name, description: '', priority: 'medium', path_type: 'happy_path',
  confidence: 0.9, approved: true, rejected: false, reviewer: null, approved_at: null, jira_issue_key: null, jira_issue_url: null,
  jira_sync_status: null, last_jira_sync_status: null,
});
const sse = (...events: [string, object][]) => events.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`).join('');

interface Fake {
  chatEnabled?: boolean;
  /** The events of the next reply. */
  reply?: () => string;
}

async function fakeBackend(page: Page, { chatEnabled = true, reply }: Fake = {}) {
  const sent: { path: string; body: any }[] = [];
  let actionStatus = 'proposed';

  await page.context().addCookies([{ name: 'better-auth.session_token', value: 'made-up', url: 'http://localhost' }]);
  // Under `next dev`, a saved dev tools position can put its badge over the chat button.
  await page.addInitScript(() => {
    document.addEventListener('DOMContentLoaded', () => {
      const style = document.createElement('style');
      style.textContent = 'nextjs-portal { display: none !important; }';
      document.head.append(style);
    });
  });
  await page.route('**/api/backend-status', (route) => route.fulfill({ json: { reachable: true } }));
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request();
    const method = request.method();
    const path = new URL(request.url()).pathname.replace('/api/v1', '');
    const body = method === 'GET' ? null : request.postDataJSON();

    if (path === '/auth/me') {
      return route.fulfill({ json: { id: 'u1', email: 'a@b.c', full_name: 'Ada Tester', role: 'Tester', permissions: PERMISSIONS, chat_enabled: chatEnabled } });
    }
    if (path === '/auth/authorize') return route.fulfill({ json: { project_id: PROJECT } });
    const project = { id: PROJECT, name: 'Shop', description: '', line_of_business: 'general', framework: 'playwright', created_at: '2026-12-01T10:00:00Z', target_url: null };
    if (path === '/projects') return route.fulfill({ json: [project] });
    if (path === `/projects/${PROJECT}`) return route.fulfill({ json: project });
    if (path.endsWith('/releases') || path.endsWith('/cycles')) return route.fulfill({ json: [] });
    if (path.endsWith('/requirements')) return route.fulfill({ json: [requirement('req-1', 'Login'), requirement('req-2', 'Checkout')] });
    if (path.endsWith('/scenarios')) return route.fulfill({ json: [scenario('s1', 'req-1', 'Valid login works')] });
    if (path.endsWith('/notes')) return route.fulfill({ json: [] });
    if (path.includes('/agent-activity/')) return route.fulfill({ json: { steps: [] } });

    // Chat
    if (path === `/projects/${PROJECT}/chat/messages` || path === '/chat/help') {
      sent.push({ path, body });
      const text = reply?.() ?? sse(
        ['thread', { thread_id: 'th-1', title: body.content }],
        ['message_start', { user_message_id: 'm1', assistant_message_id: 'm2' }],
        ['token', { text: 'Here is **bold** text. <script>window.hacked = true</script>' }],
        ['token', { text: ' ![x](https://evil.example/leak.png)' }],
        ['done', { assistant_message_id: 'm2' }],
      );
      return route.fulfill({ status: 200, headers: { 'Content-Type': 'text/event-stream' }, body: text });
    }
    if (path.endsWith('/chat/threads')) return route.fulfill({ json: { items: [{ id: 'th-1', title: 'Hello', last_activity_at: '2026-12-08T10:00:00Z' }], next_cursor: null } });
    if (path.endsWith('/action/confirm')) {
      sent.push({ path, body });
      actionStatus = 'running';
      return route.fulfill({ json: deleteAction(actionStatus) });
    }
    if (path.endsWith('/action')) {
      actionStatus = 'succeeded';
      return route.fulfill({ json: deleteAction(actionStatus) });
    }
    return route.fulfill({ status: 404, json: { detail: `Not made up: ${path}` } });
  });
  return { sent };
}

const deleteAction = (status: string) => ({
  type: 'delete_requirement', params: { requirement_id: 'req-2' }, summary: 'Tidy up',
  targets: [{ type: 'requirement', id: 'req-2', name: 'Checkout' }], danger: 'delete', status, affects: ['requirements'],
  result: status === 'succeeded' ? { summary: 'Deleted 1 records', link_view: 'requirements', link_id: null } : null, error: null,
});

const panel = (page: Page) => page.getByRole('region', { name: 'AI assistant' });

test('a reply streams in as safe Markdown, about the item on the page', async ({ page }) => {
  const { sent } = await fakeBackend(page);
  await page.goto(at('scenarios'));
  await page.getByRole('button', { name: 'Ask the AI assistant' }).click();

  // With no row open, the message is about the requirement the page chose.
  await expect(panel(page).getByText("About: requirement 'REQ-1: Login'")).toBeVisible();
  await page.getByRole('button', { name: 'Valid login works' }).click();
  await expect(panel(page).getByText("About: scenario 'Valid login works'")).toBeVisible();

  await panel(page).getByLabel('Message').fill('Why does this fail?');
  await panel(page).getByLabel('Message').press('Enter');
  await expect(panel(page).locator('strong', { hasText: 'bold' })).toBeVisible();
  expect(sent[0].body).toEqual({ thread_id: null, content: 'Why does this fail?', view_context: { view: 'scenarios', item_type: 'scenario', item_id: 's1' } });

  // Markup in a reply is text, and images are not loaded.
  expect(await page.evaluate(() => (window as any).hacked)).toBeUndefined();
  await expect(panel(page).locator('img')).toHaveCount(0);
  await expect(panel(page).locator('script')).toHaveCount(0);

  const results = await new AxeBuilder({ page }).include('section[aria-label="AI assistant"]').analyze();
  expect(results.violations).toEqual([]);
});

test('the conversation stays while you move between pages, and after a reload', async ({ page }) => {
  await fakeBackend(page);
  await page.goto(at('scenarios'));
  await page.getByRole('button', { name: 'Ask the AI assistant' }).click();
  await panel(page).getByLabel('Message').fill('Hello');
  await panel(page).getByRole('button', { name: 'Send' }).click();
  await expect(panel(page).getByText('Hello', { exact: true })).toBeVisible();

  await page.getByRole('link', { name: 'Requirement' }).click();
  await expect(page).toHaveURL(new RegExp(at('requirements')));
  await expect(panel(page).getByText('Hello', { exact: true })).toBeVisible();
  await expect(panel(page).getByText('About: Requirement')).toBeVisible();

  // The thread is a hint; after a reload it is loaded from the server.
  let loaded = false;
  await page.route(`**/chat/threads/th-1/messages*`, (route) => {
    loaded = true;
    return route.fulfill({ json: { items: [{ id: 'm1', seq: 1, role: 'user', content: 'Hello from the server', interrupted: false, action: null }], has_more: false } });
  });
  await page.reload();
  await expect(panel(page).getByText('Hello from the server')).toBeVisible();
  expect(loaded).toBe(true);
});

test('a delete runs only after DELETE is typed, then shows its result and link', async ({ page }) => {
  const { sent } = await fakeBackend(page, {
    reply: () => sse(
      ['message_start', { user_message_id: 'm1', assistant_message_id: 'm2' }],
      ['action', { message_id: 'm2', action: deleteAction('proposed') }],
      ['done', { assistant_message_id: 'm2' }],
    ),
  });
  await page.goto(at('requirements'));
  await page.getByRole('button', { name: 'Ask the AI assistant' }).click();
  await panel(page).getByLabel('Message').fill('Delete the checkout requirement');
  await panel(page).getByLabel('Message').press('Enter');

  // The main line comes from the action type, not the text the model wrote.
  await expect(panel(page).getByText('Delete requirement')).toBeVisible();
  const run = panel(page).getByRole('button', { name: 'Run' });
  await expect(run).toBeDisabled();
  await panel(page).getByLabel('Type DELETE to confirm').fill('DELETE');
  await run.click();

  await expect(panel(page).getByText('Deleted 1 records')).toBeVisible({ timeout: 10_000 });
  expect(sent.find(({ path }) => path.endsWith('/confirm'))?.body).toEqual({ confirm_text: 'DELETE' });
  await panel(page).getByRole('link', { name: 'Open requirements' }).click();
  await expect(page).toHaveURL(new RegExp(at('requirements')));
});

test('without a project the panel runs in help mode', async ({ page }) => {
  const { sent } = await fakeBackend(page);
  await page.goto('/projects');
  await page.getByRole('button', { name: 'Ask the AI assistant' }).click();
  await expect(panel(page).getByText('Need help getting started?')).toBeVisible();
  await panel(page).getByLabel('Message').fill('How do I start?');
  await panel(page).getByLabel('Message').press('Enter');
  await expect(panel(page).locator('strong', { hasText: 'bold' })).toBeVisible();
  expect(sent[0]).toEqual({ path: '/chat/help', body: { content: 'How do I start?', history: [] } });
});

test('with chat turned off there is no chat button', async ({ page }) => {
  await fakeBackend(page, { chatEnabled: false });
  await page.goto(at('requirements'));
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Ask the AI assistant' })).toHaveCount(0);
});
