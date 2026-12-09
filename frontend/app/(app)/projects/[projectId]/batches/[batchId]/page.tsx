import type { Metadata } from 'next';
import { BatchPage } from '@/components/executions/batch-page';

export const metadata: Metadata = { title: 'Batch' };

export default async function Batch({ params }: { params: Promise<{ projectId: string; batchId: string }> }) {
  const { projectId, batchId } = await params;
  return <BatchPage key={batchId} projectId={projectId} batchId={batchId} />;
}
