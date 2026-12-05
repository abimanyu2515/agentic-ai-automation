import type { Metadata } from 'next';
import { ObjectRepositoryPage } from '@/components/object-repository/object-repository-page';

export const metadata: Metadata = { title: 'Object repository' };

export default async function ObjectRepository({ params }: { params: Promise<{ projectId: string }> }) {
  return <ObjectRepositoryPage projectId={(await params).projectId} />;
}
