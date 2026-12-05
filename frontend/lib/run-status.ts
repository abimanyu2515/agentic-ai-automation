import type { Edge } from '@/lib/edge';

// How a workspace run's status looks: one badge and one left edge per status,
// so the workspace, its run list, and the run page all agree.

export type BadgeVariant = 'default' | 'secondary' | 'destructive' | 'success' | 'warning' | 'outline';

interface StatusLook {
  label: string;
  badge: BadgeVariant;
  edge: Edge | null;
}

const LOOKS: Record<string, StatusLook> = {
  queued: { label: 'Queued', badge: 'outline', edge: null },
  running: { label: 'Running', badge: 'default', edge: 'primary' },
  paused: { label: 'Paused', badge: 'warning', edge: 'warning' },
  completed: { label: 'Passed', badge: 'success', edge: 'success' },
  // The same, as FastAPI saves it.
  passed: { label: 'Passed', badge: 'success', edge: 'success' },
  failed: { label: 'Failed', badge: 'destructive', edge: 'destructive' },
  stopped: { label: 'Stopped', badge: 'secondary', edge: null },
  // A batch case that could not start, or had no script.
  error: { label: 'Error', badge: 'destructive', edge: 'destructive' },
  skipped: { label: 'Skipped', badge: 'secondary', edge: null },
};

/** An unknown status shows as itself, never as a pass. */
export function runStatusLook(status: string | undefined): StatusLook {
  if (!status) return LOOKS.queued;
  return LOOKS[status] ?? { label: status, badge: 'outline', edge: null };
}

/** A run that can still be paused, resumed, or stopped. */
export const isControllable = (status: string | undefined) =>
  status === 'running' || status === 'paused' || status === 'queued';

/** Seconds as "1m 4.2s", or a dash when there is none. */
export function formatDuration(seconds?: number): string {
  if (!seconds) return '-';
  const mins = Math.floor(seconds / 60);
  return mins ? `${mins}m ${(seconds % 60).toFixed(1)}s` : `${seconds.toFixed(1)}s`;
}

/** Date and time, e.g. "19 Nov 2026, 3:42:10 pm", in the viewer's locale. */
export function formatStarted(started?: string | number | Date): string {
  if (!started) return '-';
  const date = new Date(started);
  if (Number.isNaN(date.getTime())) return '-';
  return date.toLocaleString(undefined, {
    day: '2-digit', month: 'short', year: 'numeric',
    hour: 'numeric', minute: '2-digit', second: '2-digit',
  });
}
