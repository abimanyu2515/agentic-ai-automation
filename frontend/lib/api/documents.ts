import { api } from './client';

// The knowledge base of a project (spec 0006), for the Documents page (spec 0014, task 9).

export type IndexStatus = 'pending' | 'processing' | 'completed' | 'failed';

/** The fields the page reads from FastAPI's `Document`. */
export interface KnowledgeDocument {
  id: string;
  original_filename: string;
  mime_type: string;
  size: number;
  uploaded_at: string;
  embedding_status: IndexStatus | string;
  /** Why indexing failed. */
  error: string | null;
}

const at = (projectId: string) => `/api/v1/projects/${encodeURIComponent(projectId)}/documents`;

export const listDocuments = (projectId: string) => api<KnowledgeDocument[]>(at(projectId));

/** FastAPI checks the type (415), the size (413), and an empty file (422). */
export function uploadDocument(projectId: string, file: File) {
  const body = new FormData();
  body.append('file', file);
  return api<KnowledgeDocument>(`${at(projectId)}/upload`, { method: 'POST', body });
}

export const deleteDocument = (projectId: string, documentId: string) =>
  api<{ detail: string }>(`${at(projectId)}/${encodeURIComponent(documentId)}`, { method: 'DELETE' });
