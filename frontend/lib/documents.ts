import type { IndexStatus, KnowledgeDocument } from '@/lib/api/documents';
import type { BadgeVariant } from '@/lib/run-status';

// The Documents page (spec 0014, task 9). The same words as the old view.

export const DOCUMENT_TYPES = ['.pdf', '.docx', '.txt', '.md', '.csv', '.xlsx'];

export const INDEX_STATUS: Record<IndexStatus, { label: string; variant: BadgeVariant }> = {
  pending: { label: 'Pending', variant: 'warning' },
  processing: { label: 'Indexing…', variant: 'warning' },
  completed: { label: 'Indexed', variant: 'success' },
  failed: { label: 'Failed', variant: 'destructive' },
};

export const indexStatus = (status: string) => INDEX_STATUS[status as IndexStatus] ?? { label: status, variant: 'outline' as const };

/** The page asks again while a document is still waiting or being indexed. */
export const isIndexing = (documents: Pick<KnowledgeDocument, 'embedding_status'>[]) =>
  documents.some(({ embedding_status }) => embedding_status === 'pending' || embedding_status === 'processing');

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  const power = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  const value = bytes / 1024 ** power;
  // One decimal below 10, without a trailing `.0`.
  return `${power === 0 ? value : Number(value.toFixed(value < 10 ? 1 : 0))} ${units[power]}`;
}
