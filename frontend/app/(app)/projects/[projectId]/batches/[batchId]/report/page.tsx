import type { Metadata } from 'next';
import { ReportPage } from '@/components/executions/report-page';

export const metadata: Metadata = { title: 'Batch report' };

export default async function BatchReport({ params }: { params: Promise<{ projectId: string; batchId: string }> }) {
  const { projectId, batchId } = await params;
  return <ReportPage key={batchId} projectId={projectId} batchId={batchId} />;
}
