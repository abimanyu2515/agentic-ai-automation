import { api } from './client';

export interface Requirement {
  id: string;
  title: string;
  description: string;
  uploaded_at: string;
  priority: string;
  business_domain: string;
  requirement_id: string | null;
  requirement_title: string | null;
  jira_issue_key: string | null;
  jira_issue_url: string | null;
  release_id: string | null;
}

export interface NewRequirement {
  title: string;
  description: string;
  priority: string;
  business_domain: string;
}

const at = (projectId: string) => `/api/v1/projects/${encodeURIComponent(projectId)}/requirements`;
const one = (projectId: string, requirementId: string) => `${at(projectId)}/${encodeURIComponent(requirementId)}`;
const activity = (activityId: string) => ({ 'X-Activity-Id': activityId });
const query = (values: Record<string, string | null>) => {
  const search = new URLSearchParams(Object.entries(values).filter((entry): entry is [string, string] => Boolean(entry[1])));
  return search.size ? `?${search}` : '';
};

export const listRequirements = (projectId: string) => api<Requirement[]>(at(projectId));

export const createRequirement = (projectId: string, releaseId: string | null, requirement: NewRequirement) =>
  api<Requirement>(at(projectId), { method: 'POST', json: { ...requirement, release_id: releaseId } });

export function importRequirements(projectId: string, releaseId: string | null, file: File, activityId: string) {
  const body = new FormData();
  body.append('file', file);
  return api<Requirement[]>(`${at(projectId)}/import${query({ release_id: releaseId })}`, {
    method: 'POST', body, headers: activity(activityId),
  });
}

export const importJiraStory = (projectId: string, releaseId: string | null, issueKey: string, activityId: string) =>
  api<Requirement>(`${at(projectId)}/import-jira${query({ issue_key: issueKey, release_id: releaseId })}`, {
    method: 'POST', headers: activity(activityId),
  });

/** Turns the scenarios of the requirement into backlog items. */
export const generateBacklog = (projectId: string, requirementId: string, activityId: string) =>
  api<unknown[]>(`${one(projectId, requirementId)}/generate-backlog`, { method: 'POST', headers: activity(activityId) });

/** Sends the approved scenarios of the requirement to Jira as stories. */
export const syncToJira = (projectId: string, requirementId: string) =>
  api<{ status: string; logs: string[] }>(`${one(projectId, requirementId)}/sync-jira`, { method: 'POST' });
