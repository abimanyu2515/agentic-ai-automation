import type { Metadata } from 'next';
import { TestDataPage } from '@/components/test-data/test-data-page';

export const metadata: Metadata = { title: 'Test data' };

export default async function TestData({ params }: { params: Promise<{ projectId: string }> }) {
  return <TestDataPage projectId={(await params).projectId} />;
}
