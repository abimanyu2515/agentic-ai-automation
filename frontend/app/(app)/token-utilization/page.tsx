import { Suspense } from 'react';
import type { Metadata } from 'next';
import { PageLoading } from '@/components/page';
import { TokenUtilizationPage } from '@/components/token-usage/token-utilization-page';

export const metadata: Metadata = { title: 'Token Utilization' };

// TokenUsage.view: the shell checks it from the address (spec 0014, *Permission map*).
// The page reads `?project=`, so it renders in the browser.
export default function TokenUtilization() {
  return <Suspense fallback={<PageLoading />}><TokenUtilizationPage /></Suspense>;
}
