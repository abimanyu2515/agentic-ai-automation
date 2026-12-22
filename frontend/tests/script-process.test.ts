import { afterEach, describe, expect, it } from 'vitest';

import { scriptProcess } from '@/lib/playwright/execution-engine';

// Since spec 0027 the Next.js server holds the sign in secrets, and scripts
// run inside it. The stand-in `process` must never carry them (spec 0014).
const SERVER_SECRETS = [
  'BETTER_AUTH_SECRET',
  'BETTER_AUTH_URL',
  'DATABASE_URL',
  'RESEND_API_KEY',
  'GOOGLE_CLIENT_SECRET',
  'GITHUB_CLIENT_SECRET',
  'WORKSPACE_WEBHOOK_SECRET',
];

const saved = new Map<string, string | undefined>();

afterEach(() => {
  for (const [name, value] of saved) {
    if (value === undefined) delete process.env[name];
    else process.env[name] = value;
  }
  saved.clear();
});

function setEnv(name: string, value: string) {
  if (!saved.has(name)) saved.set(name, process.env[name]);
  process.env[name] = value;
}

describe('scriptProcess', () => {
  it('exposes none of the server secrets', () => {
    for (const name of SERVER_SECRETS) setEnv(name, `secret-${name}`);
    const env = scriptProcess('', '').env as Record<string, string>;
    for (const name of SERVER_SECRETS) expect(env[name]).toBeUndefined();
    expect(JSON.stringify(env)).not.toContain('secret-');
  });

  it('keeps the project values and is frozen', () => {
    setEnv('TARGET_URL', 'https://app.test');
    const stand = scriptProcess('tester', 'pw');
    expect(stand.env).toMatchObject({ TARGET_URL: 'https://app.test', TARGET_USERNAME: 'tester', TARGET_PASSWORD: 'pw' });
    expect(Object.isFrozen(stand.env)).toBe(true);
  });
});
