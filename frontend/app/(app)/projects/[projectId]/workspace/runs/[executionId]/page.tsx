import { RunDetails } from '@/components/workspace/run-details';

interface PageProps {
  params: Promise<{ projectId: string; executionId: string }>;
}

export default async function WorkspaceRunPage({ params }: PageProps) {
  const { projectId, executionId } = await params;
  return <RunDetails key={executionId} projectId={projectId} executionId={executionId} />;
}
