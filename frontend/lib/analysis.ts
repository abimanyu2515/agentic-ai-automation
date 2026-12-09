'use client';

import { useEffect, useState } from 'react';
import { ApiError } from '@/lib/api/client';
import type { SavedRun } from '@/lib/api/executions';

// Spec 0024: the failure analysis of a failed run lands in the background.
// Polling rules (AC-13 to AC-15): every 5 seconds, paused while the tab is hidden
// (TanStack Query does that by itself), stopped when nothing is pending, on a 401,
// 403, or 404, or when the view closes; kept going on a 5xx; given up after 10 minutes.

export const ANALYSIS_POLL_MS = 5000;
export const ANALYSIS_POLL_LIMIT_MS = 10 * 60 * 1000;
export const STILL_RUNNING_TEXT = 'Still running, refresh to check';
const STOP_STATUSES = new Set([401, 403, 404]);

export const isAnalysisPending = (run: Pick<SavedRun, 'analysis_status'> | null | undefined) => run?.analysis_status === 'pending';

/** The `refetchInterval` of a query that follows a pending analysis. */
export function analysisInterval({ isPending, error, isTimedOut }: { isPending: boolean; error: unknown; isTimedOut: boolean }): number | false {
  if (!isPending || isTimedOut) return false;
  if (error instanceof ApiError && STOP_STATUSES.has(error.status)) return false;
  return ANALYSIS_POLL_MS;
}

/** True once something has stayed pending for 10 minutes. Starts again when it stops and starts. */
export function useAnalysisTimeout(isPending: boolean): boolean {
  const [isTimedOut, setIsTimedOut] = useState(false);
  useEffect(() => {
    if (!isPending) return;
    const timer = setTimeout(() => setIsTimedOut(true), ANALYSIS_POLL_LIMIT_MS);
    return () => {
      clearTimeout(timer);
      setIsTimedOut(false);
    };
  }, [isPending]);
  return isTimedOut;
}
