import { NextRequest, NextResponse } from 'next/server';
import { executionQueue } from '@/lib/playwright/execution-queue';
import { savedScreenshotUrls } from '@/lib/server/run-files';
import { guardExecution } from '@/lib/server/run-guard';

export async function GET(request: NextRequest) {
  try {
    const { searchParams } = new URL(request.url);
    const executionId = searchParams.get('id');

    if (!executionId) {
      return NextResponse.json({ error: 'Missing execution ID' }, { status: 400 });
    }

    const guard = await guardExecution(request, 'view', executionId);
    if (!guard.ok) return guard.response;

    const execution = executionQueue.getExecution(executionId);
    if (!execution) {
      const screenshots = await savedScreenshotUrls(request, guard.projectId, executionId);
      if (!screenshots) return NextResponse.json({ error: 'Execution not found' }, { status: 404 });
      return NextResponse.json({ executionId, screenshots, allScreenshots: screenshots });
    }

    return NextResponse.json({
      executionId,
      artifacts: execution.artifacts,
      metadata: execution.metadata,
    });
  } catch (error: any) {
    return NextResponse.json({ error: error.message }, { status: 500 });
  }
}
