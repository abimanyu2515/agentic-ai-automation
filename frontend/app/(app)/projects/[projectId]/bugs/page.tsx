import type { Metadata } from 'next';
import { BugsPage } from '@/components/executions/bugs-page';

export const metadata: Metadata = { title: 'Bug reports' };

export default async function Bugs({ params }: { params: Promise<{ projectId: string }> }) {
  return <BugsPage projectId={(await params).projectId} />;
}
