import type { Metadata } from 'next';
import { ScenariosPage } from '@/components/scenarios/scenarios-page';

export const metadata: Metadata = { title: 'Scenarios' };

export default async function Scenarios({ params }: { params: Promise<{ projectId: string }> }) {
  return <ScenariosPage projectId={(await params).projectId} />;
}
