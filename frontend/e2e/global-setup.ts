import { type FullConfig, request } from '@playwright/test';

// Spec 0026, AC-20: the browser tests create projects and runs, so they refuse
// to start against a backend that keeps its data in Supabase.
const ADMIN = { email: 'admin@agenticai.com', password: 'admin123' };
const BACKEND = (process.env.BACKEND_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');

/** True when nothing listens there. Many tests need only the app, with made up answers. */
async function nothingListens(url: string): Promise<boolean> {
  try {
    await fetch(url, { redirect: 'manual', signal: AbortSignal.timeout(10_000) });
    return false;
  } catch (error) {
    return ((error as { cause?: { code?: string } }).cause?.code ?? '') === 'ECONNREFUSED';
  }
}

export default async function globalSetup(config: FullConfig) {
  const baseURL = config.projects[0].use.baseURL!;
  if (await nothingListens(baseURL)) return; // the tests themselves report a missing app
  const context = await request.newContext({ baseURL });
  try {
    const login = await context.post('/api/auth/sign-in/email', { data: ADMIN });
    if (!login.ok()) {
      // The app answers 500 itself when FastAPI is not running.
      if (login.status() === 500 && (await nothingListens(BACKEND))) return;
      throw new Error(`Can't check which database the backend uses: the admin login answered ${login.status()}. No test ran.`);
    }
    const answer = await context.get('/api/v1/settings/storage');
    if (!answer.ok()) {
      throw new Error(`Can't check which database the backend uses: the storage route answered ${answer.status()}. Restart the backend on the current code. No test ran.`);
    }
    const { database } = await answer.json();
    if (database !== 'local') {
      throw new Error('The backend uses Supabase, and these tests change data. Start it with a local database first. No test ran.');
    }
  } finally {
    await context.dispose();
  }
}
