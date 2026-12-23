// Server side only (spec 0014, AC-7). The one place that decides who may touch
// a run. FastAPI makes the decision, from the caller's own login cookie. A
// check that cannot be made never allows the request.
import { createHash, timingSafeEqual } from 'crypto';
import { NextResponse } from 'next/server';
import { executionQueue } from '@/lib/playwright/execution-queue';
import { backendUrl, WORKSPACE_SECRET_HEADER } from './backend';

export type RunAction = 'view' | 'create';
export type GuardResult = { ok: true; projectId: string } | { ok: false; response: NextResponse };
export type DeciderGuardResult = { ok: true; userId: string } | { ok: false; response: NextResponse };

const TIMEOUT_MS = 5000;
const VIEW_REUSE_MS = 10_000;
const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

// Allowed `view` answers only: one gallery makes dozens of requests. Kept on
// globalThis so every route bundle shares them.
const shared = globalThis as typeof globalThis & {
  __allowedViews?: Map<string, { projectId: string; until: number }>;
};
const allowedViews = (shared.__allowedViews ??= new Map());

function refuse(status: number, error: string): { ok: false; response: NextResponse } {
  return { ok: false, response: NextResponse.json({ error }, { status }) };
}

function digest(text: string): Buffer {
  return createHash('sha256').update(text).digest();
}

async function ask(request: Request, action: RunAction, target: { project_id: string } | { execution_id: string }): Promise<GuardResult> {
  const cookie = request.headers.get('cookie') ?? '';
  const query = new URLSearchParams({ module: 'Executions', action, ...target }).toString();
  const key = digest(`${query}\n${cookie}`).toString('hex');
  const now = Date.now();

  if (action === 'view') {
    const known = allowedViews.get(key);
    if (known && known.until > now) return { ok: true, projectId: known.projectId };
  }

  try {
    const response = await fetch(`${backendUrl()}/api/v1/auth/authorize?${query}`, {
      headers: { cookie },
      cache: 'no-store',
      redirect: 'manual',
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    const body = await response.json().catch(() => null);
    if (response.status === 200 && typeof body?.project_id === 'string') {
      if (action === 'view') {
        for (const [oldKey, entry] of allowedViews) if (entry.until <= now) allowedViews.delete(oldKey);
        allowedViews.set(key, { projectId: body.project_id, until: now + VIEW_REUSE_MS });
      }
      return { ok: true, projectId: body.project_id };
    }
    if ([401, 403, 404].includes(response.status)) {
      return refuse(response.status, typeof body?.detail === 'string' ? body.detail : 'Request refused');
    }
    console.error(`[Run guard] Unexpected answer from FastAPI: ${response.status}`);
  } catch (error) {
    console.error('[Run guard] FastAPI could not be reached:', error);
  }
  return refuse(503, 'Permission could not be checked, because the backend is not available');
}

/** For a request that names a project: a new run, or the list of runs. */
export async function guardProject(request: Request, action: RunAction, projectId: unknown): Promise<GuardResult> {
  if (typeof projectId !== 'string' || !UUID.test(projectId)) {
    return refuse(400, 'A valid projectId is required');
  }
  return ask(request, action, { project_id: projectId });
}

/**
 * For a run that exists. Its project comes from the queue, then from its
 * metadata.json (`getExecution` reads both), then from FastAPI. Never from the browser.
 */
export async function guardExecution(request: Request, action: RunAction, executionId: string): Promise<GuardResult> {
  if (!UUID.test(executionId)) return refuse(404, 'Execution not found');
  const projectId = executionQueue.getExecution(executionId)?.metadata?.projectId;
  return projectId && UUID.test(projectId)
    ? ask(request, action, { project_id: projectId })
    : ask(request, action, { execution_id: executionId });
}

/**
 * For an Admin or Superadmin's own live notifications. Better Auth validates
 * the session cookie, and the user row must still be approved, active, and an
 * Admin or Superadmin. Anything else is refused.
 */
export async function guardDecider(request: Request): Promise<DeciderGuardResult> {
  try {
    const [{ auth, authDatabase }, { queryRows }] = await Promise.all([
      import('@/lib/auth/server'),
      import('@/lib/auth/database'),
    ]);
    const session = await auth.api.getSession({ headers: request.headers });
    if (!session) return refuse(401, 'Sign in required');
    const rows = await queryRows<{ approval_status: string; is_active: boolean | number; role: string | null }>(
      authDatabase,
      "SELECT approval_status, is_active, role FROM users WHERE id = ?",
      [session.user.id],
    );
    const row = rows[0];
    if (
      !row
      || row.approval_status !== 'approved'
      || !row.is_active
      || (row.role !== 'Admin' && row.role !== 'Superadmin')
    ) {
      return refuse(403, 'Only an approved, active Admin or Superadmin may use this');
    }
    return { ok: true, userId: session.user.id };
  } catch (error) {
    console.error('[Decider guard] The sign in could not be checked:', error instanceof Error ? error.name : 'Error');
    return refuse(503, 'Permission could not be checked, because the sign in is not available');
  }
}

/** FastAPI itself, reading run status for a report. An empty secret matches nothing. */
export function hasWorkspaceSecret(request: Request): boolean {
  const expected = process.env.WORKSPACE_WEBHOOK_SECRET?.trim();
  const sent = request.headers.get(WORKSPACE_SECRET_HEADER);
  return Boolean(expected && sent) && timingSafeEqual(digest(sent!), digest(expected!));
}
