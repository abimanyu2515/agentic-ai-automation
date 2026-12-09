import { NextResponse } from 'next/server';
import { backendUrl } from '@/lib/server/backend';

export const dynamic = 'force-dynamic';

/** Does FastAPI answer? Any answer counts, also a 401 (spec 0014, AC-19). */
export async function GET() {
  const reachable = await fetch(`${backendUrl()}/api/v1/auth/me`, {
    cache: 'no-store',
    redirect: 'manual',
    signal: AbortSignal.timeout(2000),
  }).then(() => true, () => false);
  return NextResponse.json({ reachable }, { headers: { 'Cache-Control': 'no-store' } });
}
