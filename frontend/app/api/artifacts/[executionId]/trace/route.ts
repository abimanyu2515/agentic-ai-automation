import { NextRequest, NextResponse } from 'next/server';
import * as fs from 'fs/promises';
import { artifactPath } from '@/lib/playwright/artifact-path';

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ executionId: string }> }
) {
  try {
    const { executionId } = await params;
    const tracePath = artifactPath(executionId, 'trace', 'trace.zip');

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
