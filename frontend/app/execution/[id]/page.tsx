import { ExecutionRedirect } from '@/components/execution-redirect';

export default async function OldExecutionLink({ params }: { params: Promise<{ id: string }> }) {
  return <ExecutionRedirect executionId={(await params).id} />;
}
