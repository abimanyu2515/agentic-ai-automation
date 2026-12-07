import { NextRequest, NextResponse } from 'next/server';
import { forwardGet, isUuid } from '@/lib/backend-auth';

export const dynamic = 'force-dynamic';

// Loads the scripts for the workspace page from GET /api/v1/playwright/workspace,
// with the secret added on the server (spec 0020, AC-8). Every ID is checked
// to be a UUID and the query is rebuilt here, never copied from the request.
export async function GET(request: NextRequest) {
  const searchParams = request.nextUrl.searchParams;
  const projectId = searchParams.get('project_id');
  const testCaseId = searchParams.get('test_case_id');
  const testCaseIds = searchParams.get('test_case_ids');

  if (!isUuid(projectId)) {
    return NextResponse.json({ detail: 'project_id must be a UUID' }, { status: 400 });
  }
  const query = new URLSearchParams({ project_id: projectId });
  if (testCaseIds) {
    const ids = testCaseIds.split(',').map(id => id.trim()).filter(Boolean);
    if (ids.length === 0 || !ids.every(isUuid)) {
      return NextResponse.json({ detail: 'test_case_ids must be comma separated UUIDs' }, { status: 400 });
    }
    query.set('test_case_ids', ids.join(','));
  } else if (testCaseId) {
    if (!isUuid(testCaseId)) {
      return NextResponse.json({ detail: 'test_case_id must be a UUID' }, { status: 400 });
    }
    query.set('test_case_id', testCaseId);
  } else {
    return NextResponse.json({ detail: 'Either test_case_id or test_case_ids must be provided' }, { status: 400 });
  }
  return forwardGet(`/api/v1/playwright/workspace?${query.toString()}`);
}
