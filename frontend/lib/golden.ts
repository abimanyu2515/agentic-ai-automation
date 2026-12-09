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

// ── Import preview, hand edits, and promote (spec 0023) ─────────────

export const GOLDEN_TITLE_MAX = 200;
export const GOLDEN_PAGE_SIZE = 25;

/** One item per line of a steps or preconditions box, with a leading `1.`, `2)`, or `-` taken off (AC-3). */
export function goldenLines(text: string): string[] {
  return text
    .split('\n')
    .map((line) => line.replace(/^\s*(?:\d+\s*[.)]|-)\s*/, '').trim())
    .filter(Boolean);
}

interface CheckableRow {
  ref_id: string | null;
  title: string;
  steps: string[];
  expected_result: string;
}

/**
 * The backend's row checks (AC-4), so a row the tester fixes in the preview stops
 * showing its error before confirm. The backend checks every row again anyway.
 */
export function checkGoldenRows<T extends CheckableRow>(rows: T[]): (T & { errors: string[] })[] {
  const seen = new Set<string>();
  return rows.map((row) => {
    const errors: string[] = [];
    const title = row.title.trim();
    if (!title) errors.push('Title is required');
    else if (title.length > GOLDEN_TITLE_MAX) errors.push(`Title is longer than ${GOLDEN_TITLE_MAX} characters`);
    if (!row.steps.length) errors.push('At least one step is required');
    if (!row.expected_result.trim()) errors.push('Expected result is required');
    const ref = (row.ref_id ?? '').trim();
    if (ref) {
      const key = ref.toLowerCase();
      if (seen.has(key)) errors.push(`Ref id ${ref} is used by an earlier row`);
      seen.add(key);
    }
    return { ...row, errors };
  });
}

/** AC-10: what a Replace deletes and adds, said before it is sent. */
export function replaceWarning(total: number, bySource: Partial<Record<string, number>>, adding: number): string {
  const kept = [
    bySource.manual && `${bySource.manual} added by hand`,
    bySource.promote && `${bySource.promote} promoted`,
  ].filter(Boolean);
  const detail = kept.length ? ` (${kept.join(', ')})` : '';
  return `This deletes ${total} golden case${total === 1 ? '' : 's'}${detail} and adds ${adding}.`;
}

/** The toast after a promote (AC-14): how many were copied, refreshed, and skipped, and why. */
export function promoteSummary(result: { promoted: number; refreshed: number; skipped: { reason: string }[] }): string {
  const notApproved = result.skipped.filter(({ reason }) => reason === 'not approved').length;
  const other = result.skipped.filter(({ reason }) => reason !== 'not approved');
  const parts = [`${result.promoted} promoted`, `${result.refreshed} refreshed`];
  if (notApproved) parts.push(`${notApproved} skipped (not approved)`);
  if (other.length) parts.push(`${other.length} skipped (${other[0].reason})`);
  return `Golden cases: ${parts.join(', ')}`;
}

/** The Jira query the import starts with: the project's Test issues when it has a Jira key, else empty (AC-8). */
export const defaultGoldenJql = (jiraProjectKey: string | null | undefined) => {
  const key = (jiraProjectKey ?? '').trim();
  return key ? `project = ${key} AND issuetype = Test` : '';
};
