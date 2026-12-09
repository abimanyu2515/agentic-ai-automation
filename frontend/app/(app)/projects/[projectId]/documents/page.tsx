import type { Metadata } from 'next';
import { DocumentsPage } from '@/components/documents/documents-page';

export const metadata: Metadata = { title: 'Knowledge base' };

export default async function Documents({ params }: { params: Promise<{ projectId: string }> }) {
  return <DocumentsPage projectId={(await params).projectId} />;
}
