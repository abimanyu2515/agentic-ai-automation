import type { GoldenMatch } from '@/lib/api/test-cases';

export type GoldenTone = 'success' | 'warning' | 'destructive';

const NO_MATCH: GoldenMatch = { match_found: false, similarity_percentage: 0 };

/** Green from 80%, amber from 60%, red below (spec 0014, AC-26). */
export function goldenTone(score: number): GoldenTone {
  if (score >= 80) return 'success';
  if (score >= 60) return 'warning';
  return 'destructive';
}

/** A test case missing from the map has no match. A score is never made up. */
export function goldenMatchOf(comparison: Record<string, GoldenMatch>, testCaseId: string): GoldenMatch {
  return comparison[testCaseId] ?? NO_MATCH;
}

export const GOLDEN_ACCEPT = '.pdf,.csv';
export const GOLDEN_MAX_BYTES = 10 * 1024 * 1024;
