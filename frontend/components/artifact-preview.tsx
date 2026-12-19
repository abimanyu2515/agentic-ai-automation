'use client';

import { useState } from 'react';
import { DownloadIcon, FileTextIcon } from 'lucide-react';
import { EvidenceImage, EvidenceVideo, screenshotUrl, useRemovedNote } from '@/components/evidence';
import { buttonVariants } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import type { ExecutionArtifacts } from '@/lib/playwright/execution-queue';
import { cn } from '@/lib/utils';

/** Screenshots, video, report, and trace of one run. */
export function ArtifactPreview({ executionId, artifacts }: { executionId: string; artifacts: ExecutionArtifacts }) {
  const [opened, setOpened] = useState<string | null>(null);
  const base = `/api/artifacts/${encodeURIComponent(executionId)}`;
  const videoRemoved = useRemovedNote('video');
  const traceRemoved = useRemovedNote('trace');

  const hasScreenshots = artifacts.screenshots.length > 0;
  if (!hasScreenshots && !artifacts.video && !artifacts.trace && !artifacts.htmlReport) {
    return <p className="py-8 text-center text-muted-foreground">This run has no evidence yet</p>;
  }

  return (
    <div className="flex flex-col gap-6">
      {hasScreenshots && (
        <Card>
          <CardHeader><CardTitle><h3>Screenshots ({artifacts.screenshots.length})</h3></CardTitle></CardHeader>
          <CardContent>
            <ul className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              {artifacts.screenshots.map((file) => (
                <li key={file}>
                  <button
                    type="button"
                    onClick={() => setOpened(file)}
                    aria-label={`Enlarge ${file}`}
                    className="flex h-32 w-full items-center justify-center overflow-hidden rounded-lg border bg-muted outline-none hover:opacity-90 focus-visible:ring-3 focus-visible:ring-ring/50"
                  >
                    <EvidenceImage src={screenshotUrl(executionId, file)} alt={file} className="h-full w-full object-cover" />
                  </button>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}

      {artifacts.video && (
        <Card>
          <CardHeader><CardTitle><h3>Video</h3></CardTitle></CardHeader>
          <CardContent className="flex flex-col items-start gap-3">
            <EvidenceVideo src={`${base}/video`} controls preload="metadata" className="max-h-96 w-full rounded-lg border bg-muted" aria-label="Video of the run" />
            {!videoRemoved && (
              <a href={`${base}/video`} download className={cn(buttonVariants({ variant: 'outline', size: 'sm' }))}>
                <DownloadIcon data-icon="inline-start" />Download video
              </a>
            )}
          </CardContent>
        </Card>
      )}

      {(artifacts.htmlReport || artifacts.trace) && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {artifacts.htmlReport && (
            <Card size="sm">
              <CardHeader>
                <CardTitle><h3>HTML report</h3></CardTitle>
                <CardDescription>Opens with its scripts turned off.</CardDescription>
              </CardHeader>
              <CardContent>
                <a href={`${base}/report`} target="_blank" rel="noopener noreferrer" className={cn(buttonVariants({ variant: 'outline', size: 'sm' }))}>
                  <FileTextIcon data-icon="inline-start" />Open report
                </a>
              </CardContent>
            </Card>
          )}
          {artifacts.trace && (
            <Card size="sm">
              <CardHeader>
                <CardTitle><h3>Playwright trace</h3></CardTitle>
                <CardDescription>
                  Open it with <code className="font-mono text-xs">npx playwright show-trace</code> and the downloaded file.
                </CardDescription>
              </CardHeader>
              <CardContent>
                {traceRemoved ? <p className="text-sm text-muted-foreground">{traceRemoved}</p> : (
                  <a href={`${base}/trace`} download className={cn(buttonVariants({ variant: 'outline', size: 'sm' }))}>
                    <DownloadIcon data-icon="inline-start" />Download trace
                  </a>
                )}
              </CardContent>
            </Card>
          )}
        </div>
      )}

      <Dialog open={opened !== null} onOpenChange={(open) => !open && setOpened(null)}>
        <DialogContent className="sm:max-w-5xl">
          <DialogTitle className="truncate font-mono text-sm">{opened}</DialogTitle>
          {opened && (
            <EvidenceImage src={screenshotUrl(executionId, opened)} alt={opened} className="max-h-[75vh] w-full rounded-lg object-contain" />
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
