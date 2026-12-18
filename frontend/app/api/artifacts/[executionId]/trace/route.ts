import { NextRequest, NextResponse } from 'next/server';
import * as fs from 'fs/promises';
import { artifactPath } from '@/lib/playwright/artifact-path';
import { forwardFile, isInProgress, savedRunPath } from '@/lib/server/run-files';
import { guardExecution } from '@/lib/server/run-guard';

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ executionId: string }> }
) {
  try {
    const { executionId } = await params;
    const guard = await guardExecution(request, 'view', executionId);
    if (!guard.ok) return guard.response;
    const tracePath = artifactPath(executionId, 'trace', 'trace.zip');
    if (!isInProgress(executionId)) {
      return await forwardFile(request, savedRunPath(guard.projectId, executionId, 'trace'));
    }

    const fileBuffer = await fs.readFile(tracePath);
    return new Response(fileBuffer, {
      headers: {
        'Content-Type': 'application/zip',
        'Content-Disposition': `attachment; filename="trace-${executionId}.zip"`,
      },
    });
  } catch (error: any) {
    return NextResponse.json({ error: 'Trace not found' }, { status: 404 });
  }
}
