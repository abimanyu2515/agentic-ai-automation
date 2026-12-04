import { NextRequest, NextResponse } from 'next/server';
import * as fs from 'fs/promises';
import { artifactPath } from '@/lib/playwright/artifact-path';

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ executionId: string }> }
) {
  console.log("--- GET REPORT ROUTE HIT ---");
  try {
    const { executionId } = await params;
    console.log("GET REPORT executionId:", executionId);
    const reportPath = artifactPath(executionId, 'report.html');

    const fileBuffer = await fs.readFile(reportPath);
    return new Response(fileBuffer, {
      headers: {
        'Content-Type': 'text/html; charset=utf-8',
      },
    });
  } catch (error: any) {
    return NextResponse.json({ error: 'Report not found' }, { status: 404 });
  }
}
