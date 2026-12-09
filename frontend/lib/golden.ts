import type { GoldenMatch } from '@/lib/api/test-cases';

export type GoldenTone = 'success' | 'warning' | 'destructive';

const NOT_SCORED: GoldenMatch = {
  status: 'not_scored', match_found: false, similarity_percentage: null, verdict: null, reason: null,
  golden_test_case: null, stale: false, scored_at: null,
};

/** Green from 80, amber from 60, red below: the backend's verdict bands (spec 0023). */
export function goldenTone(score: number): GoldenTone {
  if (score >= 80) return 'success';
  if (score >= 60) return 'warning';
  return 'destructive';
}

/** A test case missing from the map has no score yet. A score is never made up. */
export function goldenMatchOf(comparison: Record<string, GoldenMatch>, testCaseId: string): GoldenMatch {
  return comparison[testCaseId] ?? NOT_SCORED;
}

/** The column shows only when the project has golden cases, so it is never a column of "N/A". */
export function hasGoldenCases(comparison: Record<string, GoldenMatch> | undefined): boolean {
  return Object.values(comparison ?? {}).some(({ status }) => status !== 'na');
}

export const GOLDEN_ACCEPT = '.csv,.xlsx,.json,.pdf,.docx';
export const GOLDEN_MAX_BYTES = 10 * 1024 * 1024;
