import { NextRequest, NextResponse } from 'next/server';
import { forwardGet, isUuid } from '@/lib/backend-auth';

export const dynamic = 'force-dynamic';

// Lists one project's test cases for the workspace page, with the secret
// added on the server (spec 0020, AC-8). Only this fixed backend path is
// forwarded, so the route cannot become an open read proxy.
export async function GET(
  _request: NextRequest,
  { params }: { params: Promise<{ projectId: string }> }
) {
  const { projectId } = await params;
  if (!isUuid(projectId)) {
    return NextResponse.json({ detail: 'projectId must be a UUID' }, { status: 400 });
  }
  return forwardGet(`/api/v1/projects/${projectId}/testcases`);
}
