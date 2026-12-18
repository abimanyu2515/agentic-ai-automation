import { NextRequest, NextResponse } from 'next/server';
import { executionQueue } from '@/lib/playwright/execution-queue';
import { savedScreenshotUrls } from '@/lib/server/run-files';
import { guardExecution } from '@/lib/server/run-guard';

export const dynamic = 'force-dynamic';

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ executionId: string }> }
) {
  try {
    const { executionId } = await params;
    const guard = await guardExecution(request, 'view', executionId);
    if (!guard.ok) return guard.response;

    // First try to get from execution queue
    const execution = executionQueue.getExecution(executionId);
    if (execution) {
      const namedScreenshots = (execution.artifacts.screenshots || []).map(
        f => `/api/artifacts/${executionId}/screenshot/${f}`
      );
      // Retrieve filenames from the timeline events when available
      const timelineScreenshots = (execution.timeline || [])
        .filter(e => e.details && e.details.endsWith('.png'))
        .map(e => `/api/artifacts/${executionId}/screenshot/${e.details}`);

      const allScreenshotUrls = timelineScreenshots.length > 0 
        ? timelineScreenshots 
        : namedScreenshots;

      return NextResponse.json({
        executionId,
        artifacts: execution.artifacts,
        metadata: execution.metadata,
        screenshots: allScreenshotUrls,
        allScreenshots: allScreenshotUrls,
      });
    }

    const screenshots = await savedScreenshotUrls(request, guard.projectId, executionId);
    if (!screenshots) return NextResponse.json({ error: 'Execution not found' }, { status: 404 });
    return NextResponse.json({ executionId, screenshots, allScreenshots: screenshots });
  } catch (error: any) {
    return NextResponse.json({ error: error.message }, { status: 500 });
  }
}
