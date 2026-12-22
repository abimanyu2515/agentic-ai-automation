import type { ActivityCategory, ActivityItem, ActivityOutcome, ActivityPage } from '@/lib/api/activity';
import { routes } from '@/lib/routes';

// What the Activity card shows, apart from React (spec dashboard-activity-feed).

export const PAGE_SIZE = 20;
export const POLL_MS = 30_000;

export const CATEGORY_LABEL: Record<ActivityCategory, string> = {
  authoring: 'Authoring',
  approvals: 'Approvals',
  runs: 'Runs',
  quality: 'Quality',
};

export const OUTCOME_LABEL: Record<ActivityOutcome, string> = {
  passed: 'Passed',
  failed: 'Failed',
  error: 'Error',
};

/** Every loaded page in order, each entry once (a guard while polling, AC-6). */
export function feedEntries(pages: ActivityPage[] | undefined): ActivityItem[] {
  const seen = new Set<string>();
  const entries: ActivityItem[] = [];
  for (const page of pages ?? []) {
    for (const item of page.items) {
      if (seen.has(item.id)) continue;
      seen.add(item.id);
      entries.push(item);
    }
  }
  return entries;
}

/** The page an entry opens, or null for plain text (AC-8). */
export function activityLink(item: ActivityItem): string | null {
  const record = item.record;
  if (!record) return null;
  const projectId = item.project.id;
  const requirement = record.requirement_id ?? undefined;
  switch (record.type) {
    case 'execution':
      return record.id ? routes.execution(projectId, record.id) : null;
    case 'batch_run':
      return record.id ? routes.batch(projectId, record.id) : null;
    case 'requirement':
      return routes.requirements(projectId);
    case 'scenario':
      return routes.scenarios(projectId, { requirement });
    case 'test_case':
      return routes.testCases(projectId, { requirement });
    case 'bug_report':
      return routes.bugs(projectId, { report: record.id ?? undefined });
    case 'object_repository':
      return routes.objectRepository(projectId);
    default:
      return null;
  }
}

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ['year', 365 * 24 * 3600],
  ['month', 30 * 24 * 3600],
  ['week', 7 * 24 * 3600],
  ['day', 24 * 3600],
  ['hour', 3600],
  ['minute', 60],
];

/** "5 minutes ago", "just now" under a minute (AC-3). A clock a little behind the server reads as now. */
export function relativeTime(iso: string, now: number, locale?: string): string {
  const seconds = Math.round((Date.parse(iso) - now) / 1000);
  const format = new Intl.RelativeTimeFormat(locale, { numeric: 'auto' });
  for (const [unit, size] of UNITS) {
    if (Math.abs(seconds) >= size) return format.format(Math.round(seconds / size), unit);
  }
  return 'just now';
}

/** The exact time for the title, in the browser's locale. */
export function exactTime(iso: string, locale?: string): string {
  return new Date(iso).toLocaleString(locale, { dateStyle: 'medium', timeStyle: 'medium' });
}
