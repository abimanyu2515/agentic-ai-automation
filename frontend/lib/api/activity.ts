import { api } from './client';

// The dashboard activity feed (spec dashboard-activity-feed). FastAPI's
// `ActivityFeedResponse`: newest first, paged back by an opaque cursor.

export type ActivityCategory = 'authoring' | 'approvals' | 'runs' | 'quality';
export type ActivityOutcome = 'passed' | 'failed' | 'error';
export type ActivityRecordType =
  | 'execution' | 'batch_run' | 'requirement' | 'scenario' | 'test_case' | 'bug_report' | 'object_repository';

export interface ActivityItem {
  id: string;
  /** ISO 8601, UTC. */
  timestamp: string;
  category: ActivityCategory;
  /** Plain text written by the server. Never render it as HTML. */
  summary: string;
  outcome: ActivityOutcome | null;
  actor: { kind: 'user' | 'source' | 'system'; name: string };
  project: { id: string; name: string };
  record: { type: ActivityRecordType | string; id: string | null; requirement_id: string | null } | null;
}

export interface ActivityPage {
  items: ActivityItem[];
  next_cursor: string | null;
}

function withCursor(path: string, cursor?: string | null): string {
  return cursor ? `${path}?${new URLSearchParams({ cursor })}` : path;
}

/** One project's feed. */
export function getProjectActivity(projectId: string, cursor?: string | null) {
  return api<ActivityPage>(withCursor(`/api/v1/projects/${encodeURIComponent(projectId)}/activity`, cursor));
}

/** Every existing project the user may open, together. Each item names its project. */
export function getAllActivity(cursor?: string | null) {
  return api<ActivityPage>(withCursor('/api/v1/dashboard/activity', cursor));
}
