import type { Metadata } from 'next';
import { LangSmithPage } from '@/components/langsmith/langsmith-page';

export const metadata: Metadata = { title: 'LangSmith' };

// Superadmin only: the project gate checks the role (spec 0014, *Permission map*).
export default async function LangSmith({ params }: { params: Promise<{ projectId: string }> }) {
  return <LangSmithPage projectId={(await params).projectId} />;
}
