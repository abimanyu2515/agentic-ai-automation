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
    const reportPath = artifactPath(executionId, 'report.html');
    if (!isInProgress(executionId)) {
      return await forwardFile(request, savedRunPath(guard.projectId, executionId, 'html'));
    }

    const fileBuffer = await fs.readFile(reportPath);
    return new Response(fileBuffer, {
      headers: {
        'Content-Type': 'text/html; charset=utf-8',
        // Names in a report come from tested sites and users, so its scripts stay off (spec 0014, AC-9).
        'Content-Security-Policy': "script-src 'none'; object-src 'none'; base-uri 'self'",
      },
    });
  } catch (error: any) {
    return NextResponse.json({ error: 'Report not found' }, { status: 404 });
  }
}
