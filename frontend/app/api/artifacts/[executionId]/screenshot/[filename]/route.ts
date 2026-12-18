import { NextRequest, NextResponse } from 'next/server';
import * as fs from 'fs/promises';
import { artifactPath } from '@/lib/playwright/artifact-path';
import { forwardFile, isInProgress, savedRunPath } from '@/lib/server/run-files';
import { guardExecution } from '@/lib/server/run-guard';

export const dynamic = 'force-dynamic';

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ executionId: string; filename: string }> }
) {
  try {
    const { executionId, filename } = await params;
    const guard = await guardExecution(request, 'view', executionId);
    if (!guard.ok) return guard.response;

    const screenshotPath = artifactPath(executionId, 'screenshots', filename);
    if (!isInProgress(executionId)) {
      return await forwardFile(request, savedRunPath(guard.projectId, executionId, 'screenshots', filename));
    }

    const fileBuffer = await fs.readFile(screenshotPath);
    return new Response(fileBuffer, {
      headers: { 'Content-Type': 'image/png', 'Cache-Control': 'private, max-age=300' },
    });
  } catch (error: any) {
    console.error('[Screenshot API] Error serving screenshot:', error.message);
    return NextResponse.json({ error: 'Screenshot not found' }, { status: 404 });
  }
}
