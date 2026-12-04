import { NextRequest, NextResponse } from 'next/server';
import * as fs from 'fs/promises';
import { artifactPath } from '@/lib/playwright/artifact-path';

export const dynamic = 'force-dynamic';

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ executionId: string; filename: string }> }
) {
  try {
    const { executionId, filename } = await params;
    
    const screenshotPath = artifactPath(executionId, 'screenshots', filename);

    // Read the image file
    const fileBuffer = await fs.readFile(screenshotPath);
    
    return new Response(fileBuffer, {
      headers: {
        'Content-Type': 'image/png',
        'Cache-Control': 'public, max-age=3600',
      },
    });
  } catch (error: any) {
    console.error('[Screenshot API] Error serving screenshot:', error.message);
    return NextResponse.json(
      { error: 'Screenshot not found' },
      { status: 404 }
    );
  }
}
