import { forwardGet } from '@/lib/backend-auth';

export const dynamic = 'force-dynamic';

// Lists projects for the workspace page. The secret is added here on the
// server, so it never reaches the browser (spec 0020, AC-8).
export async function GET() {
  return forwardGet('/api/v1/projects');
}
