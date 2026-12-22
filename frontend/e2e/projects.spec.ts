import { type Page, expect, test } from '@playwright/test';

// The create project form (spec 0002, AC-10). Replaces the pytest that read the old
// UI's index.html, deleted at cutover (spec nextjs-frontend, task 14). Needs only the
// app: FastAPI is made up.
async function fakeBackend(page: Page) {
  await page.context().addCookies([{ name: 'better-auth.session_token', value: 'made-up', url: 'http://localhost' }]);
  await page.route('**/api/backend-status', (route) => route.fulfill({ json: { reachable: true } }));
  await page.route('**/api/v1/**', (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api\/v1/, '');
    if (path === '/auth/me') {
      return route.fulfill({ json: { id: 'u1', email: 'ada@shop.test', full_name: 'Ada Admin', role: 'Superadmin', permissions: [] } });
    }
    if (path === '/projects' && route.request().method() === 'GET') return route.fulfill({ json: [] });
    return route.fulfill({ status: 404, json: { detail: 'Not in this test' } });
  });
}

test('the create form labels its fields, marks them required, and announces errors', async ({ page }) => {
  await fakeBackend(page);
  await page.goto('/projects');
  await page.getByRole('button', { name: 'Create new project' }).click();
  const dialog = page.getByRole('dialog', { name: 'Create new project' });

  const name = dialog.getByLabel('Project name');
  const description = dialog.getByLabel('Description');
  const url = dialog.getByLabel('Target URL');
  await expect(dialog.getByLabel('Line of business')).toBeVisible();
  await expect(url).toHaveAttribute('type', 'url');
  for (const field of [name, description, url]) await expect(field).toHaveAttribute('aria-required', 'true');

  await name.fill('Shop');
  await description.fill('The web shop');
  await url.fill('not a url');
  await dialog.getByRole('button', { name: 'Create project' }).click();

  await expect(url).toHaveAttribute('aria-invalid', 'true');
  await expect(url).toHaveAttribute('aria-describedby', 'project-url-error');
  await expect(dialog.locator('#project-url-error')).toHaveAttribute('role', 'alert');
  await expect(dialog.locator('#project-url-error')).toHaveText('Enter a valid absolute HTTP or HTTPS URL.');
  await expect(url).toBeFocused();

  await description.fill('');
  await dialog.getByRole('button', { name: 'Create project' }).click();
  await expect(description).toHaveAttribute('aria-describedby', 'project-description-error');
  await expect(dialog.locator('#project-description-error')).toHaveText('Project description is required.');
});
