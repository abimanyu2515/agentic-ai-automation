import { test, expect } from '@playwright/test';
import { assertionKey, createEngineExpect, stripAnsi } from '../../frontend/lib/playwright/engine-expect';

// The workspace engine's `expect` must give Playwright's verdicts. No backend needed:
//   npx playwright test e2e/engine-expect.spec.ts --project=chromium
const engineExpect = createEngineExpect(expect);
const FAST = { timeout: 500 };

test.beforeEach(async ({ page }) => {
  await page.setContent(`
    <h3 data-test="error">Epic sadface: Username is required</h3>
    <ul><li>a</li><li>b</li></ul>
    <input type="radio" id="styled" style="display:none"><label for="styled">Gold</label>
    <input type="radio" id="bare" style="display:none">`);
});

test('text matchers take a regular expression', async ({ page }) => {
  const error = page.locator('[data-test="error"]');
  await engineExpect(error).toHaveText(/Epic sadface: Username is required/);
  await engineExpect(error).toContainText(/username/i);
  await expect(engineExpect(error).toHaveText(/Password/, FAST)).rejects.toThrow('toHaveText');
});

test('matchers the old shim skipped now really check', async ({ page }) => {
  await engineExpect(page.locator('li')).toHaveCount(2);
  await expect(engineExpect(page.locator('li')).toHaveCount(3, FAST)).rejects.toThrow('toHaveCount');
  await expect(engineExpect(page.locator('h3')).not.toBeVisible(FAST)).rejects.toThrow('toBeVisible');
  expect(() => engineExpect(1).toBeGreaterThan(2)).toThrow();
  await expect(engineExpect(page.locator('h3'), 'Step 3').toHaveText('x', FAST)).rejects.toThrow('Step 3');
});

test('a styled radio is visible through its label', async ({ page }) => {
  await engineExpect(page.locator('#styled')).toBeVisible(FAST);
  await expect(engineExpect(page.locator('#bare')).toBeVisible(FAST)).rejects.toThrow('toBeVisible');
});

test('terminal colors are removed from errors', () => {
  expect(stripAnsi('[2mexpect([22m[31mlocator[39m)')).toBe('expect(locator)');
});

test('failures of different elements are different failures', () => {
  const failure = (locator: string, log: string) =>
    `expect(locator).toHaveText(expected) failed\n\nLocator: ${locator}\n\nCall log:\n  - ${log}`;
  expect(assertionKey(failure('a', '1'))).toBe(assertionKey(failure('a', '2')));
  expect(assertionKey(failure('a', '1'))).not.toBe(assertionKey(failure('b', '1')));
});
