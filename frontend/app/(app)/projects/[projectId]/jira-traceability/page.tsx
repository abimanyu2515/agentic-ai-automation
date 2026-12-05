import type { Metadata } from 'next';
import { JiraTraceabilityPage } from '@/components/jira/jira-traceability-page';

export const metadata: Metadata = { title: 'Jira traceability' };

export default async function JiraTraceability({ params }: { params: Promise<{ projectId: string }> }) {
  return <JiraTraceabilityPage projectId={(await params).projectId} />;
}
