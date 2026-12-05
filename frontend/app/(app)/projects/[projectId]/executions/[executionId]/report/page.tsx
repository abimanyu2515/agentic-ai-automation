import type { Metadata } from 'next';
import { ReportPage } from '@/components/executions/report-page';

export const metadata: Metadata = { title: 'Run report' };

export default async function RunReport({ params }: { params: Promise<{ projectId: string; executionId: string }> }) {
  const { projectId, executionId } = await params;
  return <ReportPage key={executionId} projectId={projectId} executionId={executionId} />;
}
