import type { Metadata } from 'next';
import { RequirementsPage } from '@/components/requirements/requirements-page';

export const metadata: Metadata = { title: 'Requirements' };

export default async function Requirements({ params }: { params: Promise<{ projectId: string }> }) {
  return <RequirementsPage projectId={(await params).projectId} />;
}
