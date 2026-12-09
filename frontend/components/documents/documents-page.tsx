'use client';

import { type DragEvent, useRef, useState } from 'react';
import { useIsMutating, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { LibraryIcon, Trash2Icon, UploadIcon } from 'lucide-react';
import { toast } from 'sonner';
import { Confirm } from '@/components/confirm';
import { LoadError, PageHeader, PageLoading } from '@/components/page';
import { useCan } from '@/components/shell/providers';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { Spinner } from '@/components/ui/spinner';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { type KnowledgeDocument, deleteDocument, listDocuments, uploadDocument } from '@/lib/api/documents';
import { DOCUMENT_TYPES, formatBytes, indexStatus, isIndexing } from '@/lib/documents';
import { keys } from '@/lib/query';
import { cn } from '@/lib/utils';

// Indexing runs in FastAPI's background, so the list asks again until it ends.
const POLL_MS = 5000;

// The knowledge base of a project (spec 0006), moved in spec 0014, task 9.
export function DocumentsPage({ projectId }: { projectId: string }) {
  const canUpload = useCan('Knowledge.create');
  const canDelete = useCan('Knowledge.delete');
  const documents = useQuery({
    queryKey: keys.documents(projectId),
    queryFn: () => listDocuments(projectId),
    refetchInterval: (query) => (isIndexing(query.state.data ?? []) ? POLL_MS : false),
  });
  const list = documents.data ?? [];

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Knowledge Base"
        description="Product documents for this project. They are indexed into the project's own knowledge base, which the chat assistant can search. Other projects never see them."
      />
      {canUpload && <UploadZone projectId={projectId} />}
      {documents.isPending && <PageLoading />}
      {!documents.data && documents.error && (
        <LoadError what="The documents" error={documents.error} onRetry={() => void documents.refetch()} />
      )}
      {documents.data && !list.length && (
        <Empty className="border">
          <EmptyHeader>
            <EmptyMedia variant="icon"><LibraryIcon /></EmptyMedia>
            <EmptyTitle><h2>No knowledge documents</h2></EmptyTitle>
            <EmptyDescription>
              {canUpload
                ? 'The knowledge base is empty. Upload PDF, DOCX, TXT, MD, CSV, or XLSX files to give this project its own searchable knowledge base.'
                : 'The knowledge base is empty. Someone with upload rights can add documents here.'}
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      )}
      {list.length > 0 && (
        <Card className="py-0">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>File name</TableHead>
                <TableHead>Type</TableHead>
                <TableHead>Size</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Uploaded</TableHead>
                {canDelete && <TableHead><span className="sr-only">Actions</span></TableHead>}
              </TableRow>
            </TableHeader>
            <TableBody>
              {list.map((document) => (
                <DocumentRow key={document.id} projectId={projectId} document={document} canDelete={canDelete} />
              ))}
            </TableBody>
          </Table>
        </Card>
      )}
    </div>
  );
}

function DocumentRow({ projectId, document, canDelete }: { projectId: string; document: KnowledgeDocument; canDelete: boolean }) {
  const client = useQueryClient();
  const status = indexStatus(document.embedding_status);
  const remove = useMutation({
    mutationFn: () => deleteDocument(projectId, document.id),
    onSuccess: () => toast.success(`Deleted ${document.original_filename}`),
    onSettled: () => client.invalidateQueries({ queryKey: keys.documents(projectId) }),
  });
  return (
    <TableRow>
      <TableCell className="min-w-48 font-medium whitespace-normal break-all">{document.original_filename}</TableCell>
      <TableCell className="font-mono text-xs text-muted-foreground">{document.mime_type}</TableCell>
      <TableCell className="font-mono text-xs">{formatBytes(document.size)}</TableCell>
      <TableCell className="whitespace-normal">
        <Badge variant={status.variant}>{status.label}</Badge>
        {document.error && <p className="mt-1 max-w-72 text-xs text-destructive">{document.error}</p>}
      </TableCell>
      <TableCell className="font-mono text-xs text-muted-foreground">{new Date(document.uploaded_at).toLocaleDateString()}</TableCell>
      {canDelete && (
        <TableCell className="text-right">
          <Confirm
            title="Delete this document?"
            description={`${document.original_filename} is removed from the knowledge base, and the chat assistant stops finding it.`}
            action="Delete" isPending={remove.isPending} onConfirm={() => remove.mutate()}
            trigger={(
              <Button variant="ghost" size="icon-sm" aria-label={`Delete ${document.original_filename}`} disabled={remove.isPending}>
                {remove.isPending ? <Spinner /> : <Trash2Icon />}
              </Button>
            )}
          />
        </TableCell>
      )}
    </TableRow>
  );
}

function UploadZone({ projectId }: { projectId: string }) {
  const client = useQueryClient();
  const picker = useRef<HTMLInputElement>(null);
  const [isOver, setIsOver] = useState(false);
  const [message, setMessage] = useState<{ text: string; isError: boolean } | null>(null);
  // Counted in the cache, so an upload still shows when you come back to the page.
  const mutationKey = ['upload-document', projectId];
  const isUploading = useIsMutating({ mutationKey }) > 0;
  const upload = useMutation({
    mutationKey,
    // The status line below says what went wrong, so no toast too.
    meta: { ownsErrors: true },
    mutationFn: (file: File) => {
      setMessage({ text: `Uploading ${file.name}…`, isError: false });
      return uploadDocument(projectId, file);
    },
    onSuccess: (document) => setMessage({ text: `${document.original_filename} uploaded. Indexing runs in the background.`, isError: false }),
    onError: (error) => setMessage({ text: `Upload failed: ${error.message}`, isError: true }),
    onSettled: () => client.invalidateQueries({ queryKey: keys.documents(projectId) }),
  });

  // FastAPI checks the type and the size, with its own limits, and says why it refused.
  const take = (file: File | undefined) => {
    if (file && !isUploading) upload.mutate(file);
  };
  const onDrop = (event: DragEvent) => {
    event.preventDefault();
    setIsOver(false);
    take(event.dataTransfer.files[0]);
  };

  return (
    <Card>
      <CardContent className="flex flex-col gap-3">
        <div
          onDragOver={(event) => {
            event.preventDefault();
            setIsOver(true);
          }}
          onDragLeave={() => setIsOver(false)}
          onDrop={onDrop}
          aria-busy={isUploading}
          className={cn('flex flex-wrap items-center gap-4 rounded-lg border border-dashed border-input p-4 transition-colors', isOver && 'border-primary bg-accent')}
        >
          <Button variant="outline" onClick={() => picker.current?.click()} disabled={isUploading}>
            {isUploading ? <Spinner data-icon="inline-start" /> : <UploadIcon data-icon="inline-start" />}Choose a file
          </Button>
          <p className="text-muted-foreground">Or drop it here. PDF, DOCX, TXT, MD, CSV, or XLSX.</p>
          <input
            ref={picker} type="file" hidden accept={DOCUMENT_TYPES.join(',')} aria-label="Knowledge document"
            onChange={(event) => {
              take(event.target.files?.[0]);
              event.target.value = ''; // so the same file can be chosen again
            }}
          />
        </div>
        <p role="status" className={cn('min-h-5 text-sm', message?.isError ? 'text-destructive' : 'text-muted-foreground')}>{message?.text}</p>
      </CardContent>
    </Card>
  );
}
