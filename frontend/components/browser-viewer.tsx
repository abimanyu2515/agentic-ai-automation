'use client';

import { PauseIcon, PlayIcon } from 'lucide-react';
import { EvidenceImage, EvidenceVideo } from '@/components/evidence';
import { Button } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import { cn } from '@/lib/utils';

interface BrowserViewerProps {
  executionId: string;
  isRunning: boolean;
  isPaused: boolean;
  /** The newest live frame of a run. The page holds the only stream. */
  liveScreenshot: string | null;
  /**
   * The newest screenshot the run saved. Shown until a live frame comes, because
   * a page opened mid run may have missed the frames sent before it.
   */
  savedScreenshot: string | null;
  /** The run saved a video. It does only when its test case has Record video on. */
  hasVideo: boolean;
  /** Left out for a role that may not control runs. */
  onPause?: () => void;
  onResume?: () => void;
}

/** The live browser while a run goes on, then its video. */
export function BrowserViewer({ executionId, isRunning, isPaused, liveScreenshot, savedScreenshot, hasVideo, onPause, onResume }: BrowserViewerProps) {
  const shown = liveScreenshot ?? savedScreenshot;
  const control = isRunning && (isPaused ? onResume : onPause);

  return (
    <div className="flex h-full flex-col overflow-hidden rounded-2xl border bg-card">
      <div className="flex items-center justify-between gap-3 border-b px-4 py-2">
        <span className="flex items-center gap-2 text-sm font-medium">
          <span aria-hidden="true" className={cn('size-2.5 rounded-full', isRunning ? 'animate-pulse bg-success' : 'bg-muted-foreground')} />
          {isRunning ? (isPaused ? 'Live, paused' : 'Live') : 'Recording'}
          <span className="font-mono text-xs text-muted-foreground">{executionId.slice(0, 8)}</span>
        </span>
        {control && (
          <Button size="icon-sm" variant="ghost" onClick={control} aria-label={isPaused ? 'Resume the run' : 'Pause the run'}>
            {isPaused ? <PlayIcon /> : <PauseIcon />}
          </Button>
        )}
      </div>

      <div className="relative flex flex-1 items-center justify-center overflow-auto bg-muted p-4">
        {isRunning ? (
          shown ? (
            <EvidenceImage key={shown} src={shown} alt="Browser view" className="max-h-full max-w-full rounded-lg border object-contain" />
          ) : (
            <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground"><Spinner />Waiting for the browser</p>
          )
        ) : !hasVideo ? (
          <p className="text-center text-sm text-muted-foreground">
            No video was recorded. To get one, turn on Record video in the test case.
          </p>
        ) : (
          <EvidenceVideo
            src={`/api/artifacts/${encodeURIComponent(executionId)}/video`}
            controls
            className="max-h-full max-w-full rounded-lg border"
            aria-label="Video of the run"
          />
        )}
      </div>
    </div>
  );
}
