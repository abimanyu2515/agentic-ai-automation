import type { Metadata } from 'next';
import { ExecutionsPage } from '@/components/executions/executions-page';

export const metadata: Metadata = { title: 'Executions' };

export default async function Executions({ params }: { params: Promise<{ projectId: string }> }) {
  return <ExecutionsPage projectId={(await params).projectId} />;
}
