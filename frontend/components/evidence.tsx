'use client';

import { type ComponentProps, useState } from 'react';
import { ImageOffIcon } from 'lucide-react';
import { cn } from '@/lib/utils';

// Screenshots and videos of a run. Evidence of runs from before the move to
// `frontend/` was not copied, so a missing file says so (spec 0014, AC-3).

export const MISSING_EVIDENCE = 'Evidence is not available for this run';

/** The address of a screenshot of a run. A path or full address is used as it is. */
export function screenshotUrl(executionId: string, file: string, folder: 'screenshot' | 'screenshots' = 'screenshot') {
  if (file.startsWith('/') || file.startsWith('http')) return file;
  return `/api/artifacts/${encodeURIComponent(executionId)}/${folder}/${encodeURIComponent(file)}`;
}

function Missing({ className }: { className?: string }) {
  return (
    <span className={cn('flex h-full w-full flex-col items-center justify-center gap-2 p-4 text-center text-xs text-muted-foreground', className)}>
      <ImageOffIcon aria-hidden="true" className="size-5" />
      {MISSING_EVIDENCE}
    </span>
  );
}

export function EvidenceImage({ className, alt, ...props }: ComponentProps<'img'> & { alt: string }) {
  const [failed, setFailed] = useState(false);
  if (failed) return <Missing />;
  // A plain <img>: evidence comes from a guarded route, not the image optimizer.
  return <img {...props} alt={alt} className={className} onError={() => setFailed(true)} />;
}

export function EvidenceVideo({ className, ...props }: ComponentProps<'video'>) {
  const [failed, setFailed] = useState(false);
  if (failed) return <Missing />;
  return <video {...props} className={className} onError={() => setFailed(true)} />;
}
