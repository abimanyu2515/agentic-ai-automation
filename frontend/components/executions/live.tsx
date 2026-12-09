'use client';

import { type ReactNode, useEffect, useRef, useState } from 'react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Spinner } from '@/components/ui/spinner';
import { type StreamState, openEventStream } from '@/lib/api/stream';
import { type LiveEvent, type LiveState, applyLive, emptyLive, endsLive } from '@/lib/executions';

/**
 * Follows one FastAPI stream while the page is open (AC-16: leaving it never stops
 * the run). A reconnect sends every event again, so the state starts over then.
 */
export function useLiveStream(url: string | null, onEvent?: (event: LiveEvent, isFirst: boolean) => void) {
  const [live, setLive] = useState<LiveState>(emptyLive);
  const [state, setState] = useState<StreamState | null>(null);
  const [attempt, setAttempt] = useState(0);
  // Read when an event arrives, so a new callback does not reopen the stream.
  const handler = useRef(onEvent);
  useEffect(() => {
    handler.current = onEvent;
  });

  useEffect(() => {
    if (!url) return;
    let isFresh = true;
    const stream = openEventStream<LiveEvent>(url, endsLive, {
      onMessage: (event) => {
        handler.current?.(event, isFresh);
        isFresh = false;
        setLive((current) => applyLive(current, event));
      },
      onState: (next) => {
        if (next === 'live') {
          isFresh = true;
          setLive(emptyLive());
        }
        setState(next);
      },
    });
    return () => stream.close();
  }, [url, attempt]);

  return { live, state, retry: () => setAttempt((count) => count + 1) };
}

/** Live, reconnecting, stopped with a Retry, or finished. */
export function StreamStatus({ state, isFinished, onRetry }: { state: StreamState | null; isFinished: boolean; onRetry: () => void }) {
  if (isFinished || state === 'ended') return <Badge role="status" variant="success">Finished</Badge>;
  if (state === 'live') return <Badge role="status">Live</Badge>;
  if (state === 'stopped') {
    return (
      <span role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
        Live updates stopped<Button size="sm" variant="outline" onClick={onRetry}>Retry</Button>
      </span>
    );
  }
  return <span role="status" className="flex items-center gap-2 text-sm text-muted-foreground"><Spinner />{state === 'reconnecting' ? 'Reconnecting' : 'Connecting'}</span>;
}

export function ProgressCard({ title, label, value, children }: { title: string; label: string; value: number; children?: ReactNode }) {
  const percent = Math.max(0, Math.min(100, value));
  return (
    <Card>
      <CardHeader><CardTitle><h2>{title}</h2></CardTitle></CardHeader>
      <CardContent className="flex flex-col gap-3">
        <div className="flex justify-between gap-2 text-sm">
          <span>{label}</span>
        </div>
        <div
          role="progressbar" aria-label={title} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}
          className="h-3 overflow-hidden rounded-full border bg-muted"
        >
          <div className="h-full bg-success transition-[width] duration-300" style={{ width: `${percent}%` }} />
        </div>
        {children}
      </CardContent>
    </Card>
  );
}

export function Counts({ counts }: { counts: LiveState['counts'] }) {
  const items = [
    { label: 'Passed', value: counts.passed, tone: 'text-success' },
    { label: 'Failed', value: counts.failed, tone: 'text-destructive' },
    { label: 'Skipped', value: counts.skipped, tone: 'text-warning' },
  ];
  return (
    <div className="grid grid-cols-3 gap-4">
      {items.map(({ label, value, tone }) => (
        <Card key={label} size="sm">
          <CardContent className="flex flex-col items-center gap-1">
            <span className={`font-mono text-2xl font-semibold ${tone}`}>{value}</span>
            <span className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{label}</span>
          </CardContent>
        </Card>
      ))}
    </div>
  );
}

/** Where the navigation planner thinks the tested app is. */
export function AppStateCard({ appState }: { appState: LiveState['appState'] }) {
  const facts: [string, ReactNode][] = [
    ['Current state', appState.current ?? '-'],
    ['Next required state', appState.next ?? '-'],
    ['Navigation decision', appState.decision ?? '-'],
    ['Current retry', appState.retry],
    ['Current dataset row', appState.row ?? '-'],
  ];
  return (
    <Card>
      <CardHeader><CardTitle><h2>Application state</h2></CardTitle></CardHeader>
      <CardContent>
        <dl className="grid grid-cols-2 gap-3 text-sm">
          {facts.map(([label, value]) => (
            <div key={label} className="flex flex-col gap-0.5">
              <dt className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{label}</dt>
              <dd className="font-medium break-words">{value}</dd>
            </div>
          ))}
        </dl>
      </CardContent>
    </Card>
  );
}
