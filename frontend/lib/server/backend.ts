// Server side only (spec 0009). The workspace proves who it is to FastAPI
// with a shared secret, read from .env.local. Never import this from a
// client component: the secret must not reach the browser bundle.

export const WORKSPACE_SECRET_HEADER = 'X-Webhook-Secret';

/** Where FastAPI listens. Every server side call to it starts with this. */
export function backendUrl(): string {
  return (process.env.BACKEND_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');
}

/** The secret header, or no header when WORKSPACE_WEBHOOK_SECRET is unset (FastAPI then answers 503). */
export function workspaceSecretHeaders(): Record<string, string> {
  const secret = process.env.WORKSPACE_WEBHOOK_SECRET;
  return secret ? { [WORKSPACE_SECRET_HEADER]: secret } : {};
}

/** A view of the old UI, which FastAPI serves until the cutover (spec 0014, task 14). */
export function oldAppUrl(view: string): string {
  return `${backendUrl().replace('//127.0.0.1', '//localhost')}/#/${view}`;
}
