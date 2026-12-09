import { expect, test } from 'vitest';
import { ApiError } from '../lib/api/client';
import { ANALYSIS_POLL_MS, analysisInterval, isAnalysisPending } from '../lib/analysis';

// Spec 0024, AC-13 to AC-15: when a page follows a failure analysis that runs in the background.

test('only a pending analysis is followed', () => {
  expect(isAnalysisPending({ analysis_status: 'pending' })).toBe(true);
  expect(['done', 'fallback', 'skipped', null, undefined].map((status) => isAnalysisPending({ analysis_status: status as never }))).toEqual([false, false, false, false, false]);
  expect(isAnalysisPending(null)).toBe(false);
});

test('polls every 5 seconds while pending, and stops when it lands or after 10 minutes', () => {
  expect(analysisInterval({ isPending: true, error: null, isTimedOut: false })).toBe(ANALYSIS_POLL_MS);
  expect(ANALYSIS_POLL_MS).toBe(5000);
  expect(analysisInterval({ isPending: false, error: null, isTimedOut: false })).toBe(false);
  expect(analysisInterval({ isPending: true, error: null, isTimedOut: true })).toBe(false);
});

test('stops on 401, 403, and 404, and keeps going on a server error', () => {
  for (const status of [401, 403, 404]) {
    expect(analysisInterval({ isPending: true, error: new ApiError(status, 'no'), isTimedOut: false })).toBe(false);
  }
  expect(analysisInterval({ isPending: true, error: new ApiError(503, 'down'), isTimedOut: false })).toBe(ANALYSIS_POLL_MS);
});
