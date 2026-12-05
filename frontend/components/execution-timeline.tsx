'use client';

import { CircleAlertIcon, CircleCheckIcon, CircleXIcon, InfoIcon } from 'lucide-react';
import type { TimelineEvent } from '@/lib/playwright/execution-queue';
import { cn } from '@/lib/utils';

// One look per event type: an icon, and the same colored left edge the cards use.
const LOOKS = {
  success: { Icon: CircleCheckIcon, icon: 'text-success', edge: 'border-l-success', label: 'Passed' },
  error: { Icon: CircleXIcon, icon: 'text-destructive', edge: 'border-l-destructive', label: 'Error' },
  warning: { Icon: CircleAlertIcon, icon: 'text-warning', edge: 'border-l-warning', label: 'Warning' },
  info: { Icon: InfoIcon, icon: 'text-primary', edge: 'border-l-chart-1', label: 'Info' },
} as const;

/** The clock time of an ISO timestamp, or nothing when it has none. */
const clockOf = (timestamp: string) => timestamp?.split('T')[1]?.split('.')[0] ?? '';

export function ExecutionTimeline({ events, isLoading = false }: { events: TimelineEvent[]; isLoading?: boolean }) {
  if (events.length === 0) {
    return (
      <p role="status" className="py-8 text-center text-muted-foreground">
        {isLoading ? 'Waiting for events' : 'No timeline events yet'}
      </p>
    );
  }

  return (
    <ol className="flex flex-col gap-2">
      {events.map((event, index) => {
        const look = LOOKS[event.type] ?? LOOKS.info;
        return (
          <li key={index} className={cn('flex gap-3 rounded-lg border border-l-4 bg-card p-3', look.edge)}>
            <look.Icon aria-label={look.label} className={cn('mt-0.5 size-5 shrink-0', look.icon)} />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-baseline gap-x-2">
                <span className="font-mono text-xs text-muted-foreground">{clockOf(event.timestamp)}</span>
                <span className="font-medium">{event.event}</span>
                <span className="font-mono text-xs text-muted-foreground">+{event.time.toFixed(2)}s</span>
              </div>
              {event.details && <p className="mt-1 text-sm break-all text-muted-foreground">{event.details}</p>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
