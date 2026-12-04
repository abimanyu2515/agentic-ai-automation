import { NextRequest, NextResponse } from 'next/server';
import { executionQueue } from '@/lib/playwright/execution-queue';
import * as fs from 'fs/promises';
import { artifactPath } from '@/lib/playwright/artifact-path';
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
      // If execution not in queue, try to read screenshots from disk
      try {
        const screenshotsDir = artifactPath(executionId, 'screenshots');
        const files = await fs.readdir(screenshotsDir);
        // Filter for named screenshots (not live-XXXXX.png)
        const namedScreenshots = files
          .filter(f => f.endsWith('.png') && !f.startsWith('live-'))
          .sort();
        
        const allScreenshots = files.filter(f => f.endsWith('.png')).sort();
        const screenshotUrls = namedScreenshots.map(f => `/api/artifacts/${executionId}/screenshot/${f}`);
        const allScreenshotUrls = allScreenshots.map(f => `/api/artifacts/${executionId}/screenshot/${f}`);
        
        return NextResponse.json({
          executionId,
          screenshots: screenshotUrls,
          allScreenshots: allScreenshotUrls,
        });
      } catch (err) {
        return NextResponse.json({ error: 'Execution not found' }, { status: 404 });
      }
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
