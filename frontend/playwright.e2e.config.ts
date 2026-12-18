import { defineConfig, devices } from '@playwright/test';

// Not `playwright.config.ts`: a generated run in artifacts/ must never pick this up.
// The tests with a login need FastAPI and the app running.
export default defineConfig({
  testDir: './e2e',
  // Stops when the backend uses Supabase (spec 0026).
  globalSetup: './e2e/global-setup.ts',
  outputDir: './test-results',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  reporter: 'list',
  use: {
    baseURL: process.env.E2E_BASE_URL || 'http://localhost:3000',
    trace: 'on-first-retry',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
