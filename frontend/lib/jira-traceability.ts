import type { Scenario } from '@/lib/api/scenarios';
import type { BadgeVariant } from '@/lib/run-status';

// Jira traceability (spec 0014, task 9). The same status words as the old view.

export interface JiraStatus {
  label: string;
  variant: BadgeVariant;
}

/** The Jira status of a scenario: the last sync result first, then the sync status, else Pending. */
export function jiraStatus({ last_jira_sync_status, jira_sync_status }: Pick<Scenario, 'last_jira_sync_status' | 'jira_sync_status'>): JiraStatus {
  const raw = (last_jira_sync_status || jira_sync_status || 'Pending').trim();
  const value = raw.toLowerCase();
  const isSync = value.includes('sync');
  if (['success', 'done', 'passed'].includes(value)) return { label: 'Done', variant: 'success' };
  if (['in progress', 'in_progress'].includes(value)) return { label: 'In Progress', variant: 'default' };
  if (['sync_pending', 'sync pending', 'pending'].includes(value)) return { label: isSync ? 'Sync Pending' : 'Pending', variant: 'warning' };
  if (['sync_failed', 'sync failed', 'failed', 'error'].includes(value)) return { label: isSync ? 'Sync Failed' : 'Failed', variant: 'destructive' };
  return { label: raw, variant: 'secondary' };
}

/** A link from FastAPI, only when it is http or https. Anything else is not shown as a link. */
export function safeLink(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const { protocol } = new URL(url);
    return protocol === 'http:' || protocol === 'https:' ? url : null;
  } catch {
    return null;
  }
}
