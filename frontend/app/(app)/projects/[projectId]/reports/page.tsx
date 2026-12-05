import type { Metadata } from 'next';
import { ReportsPage } from '@/components/executions/reports-page';

export const metadata: Metadata = { title: 'Reports' };

export default async function Reports({ params }: { params: Promise<{ projectId: string }> }) {
  return <ReportsPage projectId={(await params).projectId} />;
}
