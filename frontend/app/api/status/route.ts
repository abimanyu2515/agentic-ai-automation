import { NextRequest, NextResponse } from 'next/server';
import * as fs from 'fs/promises';
import { executionQueue } from '@/lib/playwright/execution-queue';
import { artifactPath } from '@/lib/playwright/artifact-path';
import { backendUrl } from '@/lib/server/backend';
import { guardExecution, guardProject, hasWorkspaceSecret } from '@/lib/server/run-guard';

export const dynamic = 'force-dynamic';

const basename = (file: string | null | undefined) => (file ? file.split(/[\\/]/).pop() : undefined);

// A run saved by FastAPI, in the shape the queue uses.
function fromSaved(saved: any, projectId: string) {
  const screenshot = basename(saved.screenshot_path);
  return {
    metadata: {
      executionId: saved.id,
      projectId,
      browser: 'chromium',
      status: saved.status, // e.g. 'passed', 'failed', 'error'
      started: saved.executed_at,
      finished: saved.executed_at,
      duration: saved.duration_seconds,
      testCycleId: saved.test_cycle_id,
      batchId: saved.batch_id,
      testCaseIds: [saved.test_case_id],
    },
    script: '',
    timeline: [] as any[],
    artifacts: {
      screenshots: screenshot ? [screenshot] : [],
      video: basename(saved.video_path),
      trace: basename(saved.trace_path),
    },
    error: saved.error_message,
  };
}

async function readBackend(path: string, cookie: string): Promise<any | null> {
  try {
    const response = await fetch(`${backendUrl()}${path}`, { headers: { cookie }, cache: 'no-store' });
    return response.ok ? await response.json() : null;
  } catch (err) {
    console.error(`[API Status] Failed to read ${path}:`, err);
    return null;
  }
}

// The steps of a finished run, from its report.html.
async function timelineFromReport(executionId: string): Promise<any[]> {
  try {
    const report = await fs.readFile(artifactPath(executionId, 'report.html'), 'utf8');
    const steps = report.matchAll(/<span class="step-num">Step (\d+)<\/span>\s*<span class="step-title">([^<]+)<\/span>/g);
    return Array.from(steps, (step, index) => ({
      timestamp: new Date().toISOString(),
      time: index * 2.0,
      event: step[2],
      type: 'info',
    }));
  } catch {
    return [];
  }
}

// Only the workspace queue writes metadata.json, so it marks a workspace run.
async function isWorkspaceRun(executionId: string): Promise<boolean> {
  try {
    await fs.access(artifactPath(executionId, 'metadata.json'));
    return true;
  } catch {
    return false;
  }
}

// `projectId` is null for FastAPI itself, which asks with the secret.
async function oneExecution(executionId: string, projectId: string | null, cookie: string) {
  const execution = executionQueue.getExecution(executionId);
  if (execution) return NextResponse.json(execution);

  const row = projectId
    ? (await readBackend(`/api/v1/projects/${projectId}/executions/${executionId}`, cookie))?.execution
    : await readBackend(`/api/v1/executions/${encodeURIComponent(executionId)}`, cookie);
  if (!row) {
    return NextResponse.json({ error: 'Execution not found' }, { status: 404 });
  }
  const saved = fromSaved(row, projectId ?? row.project_id);
  saved.timeline = await timelineFromReport(executionId);
  if (saved.error) {
    saved.timeline.push({
      timestamp: new Date().toISOString(),
      time: saved.metadata.duration || 1.0,
      event: 'Execution Failure',
      details: saved.error,
      type: 'error',
    });
  }
  return NextResponse.json(saved);
}

async function projectExecutions(projectId: string, cookie: string) {
  const merged = new Map<string, any>();
  const saved = await readBackend(`/api/v1/projects/${encodeURIComponent(projectId)}/executions`, cookie);
  for (const row of Array.isArray(saved) ? saved : []) {
    merged.set(row.id, fromSaved(row, projectId));
  }

  // The queue's own copy of a run wins, because it has the script and timeline.
  const known = executionQueue.getAllExecutions().filter((run) => run.metadata?.projectId === projectId);
  for (const run of known) merged.set(run.metadata.executionId, run);

  const knownIds = new Set(known.map((run) => run.metadata.executionId));
  const ids = Array.from(merged.keys());
  const isWorkspace = await Promise.all(ids.map((id) => knownIds.has(id) || isWorkspaceRun(id)));

  const current = executionQueue.getCurrentExecution();
  return NextResponse.json({
    executions: Array.from(merged.values()).sort(
      (a, b) => new Date(b.metadata.started).getTime() - new Date(a.metadata.started).getTime(),
    ),
    queue: executionQueue.getQueue().filter((id) => knownIds.has(id)),
    current: current && knownIds.has(current) ? current : null,
    // Another project's run is active. Its ID stays private.
    busy: current !== null && !knownIds.has(current),
    workspaceIds: ids.filter((_, index) => isWorkspace[index]),
  });
}

export async function GET(request: NextRequest) {
  const id = request.nextUrl.searchParams.get('id');
  const projectId = request.nextUrl.searchParams.get('projectId');
  if (Boolean(id) === Boolean(projectId)) {
    return NextResponse.json({ error: 'Send exactly one of id or projectId' }, { status: 400 });
  }
  const cookie = request.headers.get('cookie') ?? '';

  try {
    // report_service.py reads the steps of a run with the workspace secret.
    if (hasWorkspaceSecret(request)) {
      return id ? await oneExecution(id, null, cookie) : await projectExecutions(projectId!, cookie);
    }
    const guard = id
      ? await guardExecution(request, 'view', id)
      : await guardProject(request, 'view', projectId);
    if (!guard.ok) return guard.response;
    return id
      ? await oneExecution(id, guard.projectId, cookie)
      : await projectExecutions(guard.projectId, cookie);
  } catch (err) {
    const errorMsg = err instanceof Error ? err.message : String(err);
    return NextResponse.json({ error: errorMsg }, { status: 500 });
  }
}

export async function PUT(request: NextRequest) {
  const id = request.nextUrl.searchParams.get('id');
  const action = request.nextUrl.searchParams.get('action');
  if (!id || !action) {
    return NextResponse.json({ error: 'Missing id or action' }, { status: 400 });
  }

  const guard = await guardExecution(request, 'create', id);
  if (!guard.ok) return guard.response;

  try {
    const execution = executionQueue.getExecution(id);
    if (!execution) {
      return NextResponse.json({ error: 'Execution not found' }, { status: 404 });
    }

    switch (action) {
      case 'pause':
        executionQueue.pauseExecution(id);
        break;
      case 'resume':
        executionQueue.resumeExecution(id);
        break;
      case 'stop':
        executionQueue.stopExecution(id);
        break;
      default:
        return NextResponse.json({ error: 'Invalid action' }, { status: 400 });
    }

    return NextResponse.json(execution);
  } catch (err) {
    const errorMsg = err instanceof Error ? err.message : String(err);
    return NextResponse.json({ error: errorMsg }, { status: 500 });
  }
}
