// Server side only (spec 0009). The workspace proves who it is to FastAPI
// with a shared secret, read from .env.local. Never import this from a
// client component: the secret must not reach the browser bundle.

export const WORKSPACE_SECRET_HEADER = 'X-Webhook-Secret';

/** Where FastAPI listens. Every server side call to it starts with this. */
export function backendUrl(): string {
  return (process.env.BACKEND_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');
}

/**
 * The secret header, or no header when WORKSPACE_WEBHOOK_SECRET is unset. FastAPI
 * then answers 401 on the read routes (they also accept a login) and 503 on the
 * routes that only take the secret. forwardGet answers 503 itself instead.
 */
export function workspaceSecretHeaders(): Record<string, string> {
  const secret = process.env.WORKSPACE_WEBHOOK_SECRET;
  return secret ? { [WORKSPACE_SECRET_HEADER]: secret } : {};
}

/** A view of the old UI, which FastAPI serves until the cutover (spec 0014, task 14). */
export function oldAppUrl(view: string): string {
  return `${backendUrl().replace('//127.0.0.1', '//localhost')}/#/${view}`;
}

export type RunCheck = { allowed: true; script: string } | { allowed: false; status: number; error: string };

/**
 * Ask FastAPI whether this script may run for this test case (spec 0015, AC-4).
 * The answer holds the approved script, and the caller runs that one. When the
 * check cannot be made, the script does not run.
 */
export async function checkRun(projectId: unknown, testCaseId: string, script: string): Promise<RunCheck> {
  let response: Response;
  try {
    response = await fetch(`${backendUrl()}/api/v1/playwright/run-check`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...workspaceSecretHeaders() },
      body: JSON.stringify({ project_id: projectId, test_case_id: testCaseId, script }),
    });
  } catch {
    return { allowed: false, status: 502, error: 'Approval could not be checked because the backend is unreachable' };
  }
  const data = await response.json().catch(() => null);
  if (response.ok && typeof data?.script === 'string') {
    return { allowed: true, script: data.script };
  }
  const detail = typeof data?.detail === 'string' ? data.detail : `Approval could not be checked (status ${response.status})`;
  return { allowed: false, status: response.ok ? 502 : response.status, error: detail };
}

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** True for a canonical UUID. The read proxies refuse anything else, so they never forward a crafted path. */
export function isUuid(value: unknown): value is string {
  return typeof value === 'string' && UUID_PATTERN.test(value);
}

/**
 * Forward a GET to FastAPI with the workspace secret, passing status and body
 * back (spec 0020, AC-8). `path` must be a fixed backend path built by the
 * caller from validated values, never a path taken from the request.
 */
export async function forwardGet(path: string): Promise<Response> {
  if (!process.env.WORKSPACE_WEBHOOK_SECRET) {
    // Without this, FastAPI's 401 "access token is missing" hides the real cause.
    return Response.json(
      { detail: 'WORKSPACE_WEBHOOK_SECRET is not set for the workspace. Set it in .env.local to the backend value and restart.' },
      { status: 503 },
    );
  }
  let response: Response;
  try {
    response = await fetch(`${backendUrl()}${path}`, { headers: workspaceSecretHeaders(), cache: 'no-store' });
  } catch (err) {
    console.error('[Workspace proxy] Backend unreachable for GET:', err);
    return Response.json({ detail: 'Backend unreachable' }, { status: 502 });
  }
  const text = await response.text();
  return new Response(text, {
    status: response.status,
    headers: { 'Content-Type': response.headers.get('Content-Type') || 'application/json' },
  });
}

/** Forward a JSON PUT to FastAPI with the workspace secret, passing status and body back. */
export async function forwardPut(path: string, body: unknown): Promise<Response> {
  const response = await fetch(`${backendUrl()}${path}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...workspaceSecretHeaders() },
    body: JSON.stringify(body),
  });
  const text = await response.text();
  return new Response(text, {
    status: response.status,
    headers: { 'Content-Type': response.headers.get('Content-Type') || 'application/json' },
  });
}
