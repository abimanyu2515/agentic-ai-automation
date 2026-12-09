import type { Metadata } from 'next';
import { TestCasesPage } from '@/components/test-cases/test-cases-page';

export const metadata: Metadata = { title: 'Test cases' };

export default async function TestCases({ params }: { params: Promise<{ projectId: string }> }) {
  return <TestCasesPage projectId={(await params).projectId} />;
}
