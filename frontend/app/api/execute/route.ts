import { NextRequest, NextResponse } from 'next/server';
import { executionQueue } from '@/lib/playwright/execution-queue';
import { ExecutionEngine } from '@/lib/playwright/execution-engine';
import { artifactPath } from '@/lib/playwright/artifact-path';
import { guardProject } from '@/lib/server/run-guard';
import { checkRun } from '@/lib/server/backend';

export async function POST(request: NextRequest) {
  let body: any;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: 'Request body must be JSON' }, { status: 400 });
  }

  const guard = await guardProject(request, 'create', body?.projectId);
  if (!guard.ok) return guard.response;

  try {
    const { script: requestedScript, requirementId, scenarioIds, testCaseIds, browser, testCycleId, batchId } = body;
    const { projectId } = guard;
    console.log(`[API Execute] Received script run request. projectId: "${projectId}", testCaseIds: ${JSON.stringify(testCaseIds)}, browser: "${browser}", testCycleId: "${testCycleId}", batchId: "${batchId}"`);

    if (!requestedScript || typeof requestedScript !== 'string') {
      return NextResponse.json({ error: 'Script is required' }, { status: 400 });
    }

    // Spec 0015, AC-4: a run for a test case needs an approval, and runs the
    // stored script. A script with no test case is a draft and runs as sent.
    const ids: unknown = testCaseIds ?? [];
    if (!Array.isArray(ids) || ids.some((id) => typeof id !== 'string' || !id)) {
      return NextResponse.json({ error: 'testCaseIds must be a list of IDs' }, { status: 400 });
    }
    let script: string = requestedScript;
    // Each test case turns its own video on. A draft never records.
    let recordVideo = false;
    for (const id of ids) {
      const check = await checkRun(projectId, id, requestedScript);
      if (!check.allowed) {
        return NextResponse.json({ error: check.error }, { status: check.status });
      }
      script = check.script;
      recordVideo ||= check.recordVideo;
    }

    // Create execution in queue with metadata
    const executionId = executionQueue.createExecution(script, {
      projectId,
      requirementId,
      scenarioIds,
      testCaseIds,
      testCycleId,
      batchId,
      browser,
    });

    // Validate script
    const engine = new ExecutionEngine();
    const validation = await engine.validateScript(script);
    if (!validation.valid) {
      executionQueue.setError(executionId, validation.error || 'Invalid script');
      return NextResponse.json({ executionId, error: validation.error }, { status: 400 });
    }

    // Start execution asynchronously (don't await)
    executionQueue.runInTurn(executionId, () => engine.run({
      executionId,
      script,
      artifactDir: artifactPath(executionId),
      recordVideo,
      recordTrace: true,
    })).catch((error) => {
      console.error('[API] Execution error:', error);
      executionQueue.setError(executionId, error.message);
    });

    // Return execution metadata immediately
    const execution = executionQueue.getExecution(executionId);
    return NextResponse.json({
      executionId,
      status: 'queued',
      metadata: execution?.metadata,
      timeline: execution?.timeline,
    });
  } catch (error: any) {
    return NextResponse.json({ error: error.message }, { status: 500 });
  }
}
