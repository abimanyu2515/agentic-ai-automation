import type { Metadata } from 'next';
import { BackendRunPage } from '@/components/executions/run-page';

export const metadata: Metadata = { title: 'Run' };

export default async function BackendRun({ params }: { params: Promise<{ projectId: string; executionId: string }> }) {
  const { projectId, executionId } = await params;
  return <BackendRunPage key={executionId} projectId={projectId} executionId={executionId} />;
}
