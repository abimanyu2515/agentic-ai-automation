'use client';

import { type ComponentProps, type ReactNode, createContext, useContext, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ImageOffIcon } from 'lucide-react';
import { type RunFiles, listRunFiles } from '@/lib/api/executions';
import { keys } from '@/lib/query';
import { fileOfKind, removedNote, screenshotAt } from '@/lib/run-files';
import { cn } from '@/lib/utils';

// Screenshots and videos of a run. Evidence of runs from before the move to
// `frontend/` was not copied, so a missing file says so (spec 0014, AC-3).

export const MISSING_EVIDENCE = 'Evidence is not available for this run';

/** The address of a screenshot of a run. A path or full address is used as it is. */
export function screenshotUrl(executionId: string, file: string, folder: 'screenshot' | 'screenshots' = 'screenshot') {
  if (file.startsWith('/') || file.startsWith('http')) return file;
  return `/api/artifacts/${encodeURIComponent(executionId)}/${folder}/${encodeURIComponent(file)}`;
}

const RunFilesContext = createContext<RunFiles | undefined>(undefined);

/** Lets the evidence inside say why a file is gone (spec 0026, AC-16). Give no project while the run goes on. */
export function RunFilesProvider({ projectId, executionId, children }: { projectId: string | undefined; executionId: string; children: ReactNode }) {
  const files = useQuery({
    queryKey: keys.runFiles(projectId ?? '', executionId),
    queryFn: () => listRunFiles(projectId!, executionId),
    enabled: Boolean(projectId),
  });
  return <RunFilesContext value={files.data}>{children}</RunFilesContext>;
}

/** Why the run's video or trace is gone, or null when it is not. */
export function useRemovedNote(kind: 'video' | 'trace'): string | null {
  const files = useContext(RunFilesContext);
  return removedNote(files, fileOfKind(files, kind));
}

function Missing({ className, note }: { className?: string; note?: string | null }) {
  return (
    <span className={cn('flex h-full w-full flex-col items-center justify-center gap-2 p-4 text-center text-xs text-muted-foreground', className)}>
      <ImageOffIcon aria-hidden="true" className="size-5" />
      {note ?? MISSING_EVIDENCE}
    </span>
  );
}

export function EvidenceImage({ className, alt, ...props }: ComponentProps<'img'> & { alt: string }) {
  const [failed, setFailed] = useState(false);
  const files = useContext(RunFilesContext);
  // Checked before the image: the browser may still hold a copy of a removed file.
  const note = removedNote(files, typeof props.src === 'string' ? screenshotAt(files, props.src) : undefined);
  if (failed || note) return <Missing note={note} />;
  // A plain <img>: evidence comes from a guarded route, not the image optimizer.
  return <img {...props} alt={alt} className={className} onError={() => setFailed(true)} />;
}

export function EvidenceVideo({ className, ...props }: ComponentProps<'video'>) {
  const [failed, setFailed] = useState(false);
  const note = useRemovedNote('video');
  if (failed || note) return <Missing note={note} />;
  return <video {...props} className={className} onError={() => setFailed(true)} />;
}
