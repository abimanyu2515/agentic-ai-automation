import type { ProvenanceMap } from '@/lib/ai-provenance';
import type { QualityReport } from '@/lib/quality';
import { api } from './client';

export interface Scenario {
  id: string;
  requirement_id: string;
  scenario_ref_id: string | null;
  scenario_name: string;
  description: string;
  priority: string;
  path_type: string;
  confidence: number;
  approved: boolean;
  rejected: boolean;
  reviewer: string | null;
  approved_at: string | null;
  jira_issue_key: string | null;
  jira_issue_url: string | null;
  jira_sync_status: string | null;
  /** The result of the last sync. Jira traceability reads it before `jira_sync_status`. */
  last_jira_sync_status?: string | null;
  /** `content` (spec 0017). */
  ai_provenance?: ProvenanceMap;
  /** The quality check before review (spec 0028). */
  quality_report?: QualityReport | null;
}

export type ScenarioChange = Partial<Pick<Scenario, 'scenario_name' | 'description' | 'priority' | 'approved' | 'rejected'>> & {
  /** What the reviewer wants changed; teaches later generations (spec 0028). */
  feedback?: string;
};

const inProject = (projectId: string) => `/api/v1/projects/${encodeURIComponent(projectId)}`;
const at = (projectId: string) => `${inProject(projectId)}/scenarios`;
const one = (projectId: string, scenarioId: string) => `${at(projectId)}/${encodeURIComponent(scenarioId)}`;

export const listScenarios = (projectId: string) => api<Scenario[]>(at(projectId));

/** `count` is a maximum: without it the requirement decides. `append` only fills gaps, so it can add none. `replace` deletes the scenarios the requirement has, and their test cases, once the new ones are ready. */
export const generateScenarios = (
  projectId: string, requirementId: string, request: { count?: number; mode: 'append' | 'replace' }, activityId: string,
) =>
  api<Scenario[]>(`${inProject(projectId)}/requirements/${encodeURIComponent(requirementId)}/generate-scenarios`, {
    method: 'POST', json: request, headers: { 'X-Activity-Id': activityId },
  });

/** Rejecting a scenario also deletes its test cases. */
export const updateScenario = (projectId: string, scenarioId: string, change: ScenarioChange) =>
  api<Scenario>(one(projectId, scenarioId), { method: 'PUT', json: change });

export const deleteScenario = (projectId: string, scenarioId: string) => api(one(projectId, scenarioId), { method: 'DELETE' });

export const duplicateScenario = (projectId: string, scenarioId: string) =>
  api<Scenario>(`${at(projectId)}/duplicate/${encodeURIComponent(scenarioId)}`, { method: 'POST' });

const notesOf = (scenarioId: string) => `/api/v1/scenarios/${encodeURIComponent(scenarioId)}/notes`;
export const listScenarioNotes = (scenarioId: string) => api<string[]>(notesOf(scenarioId));
export const addScenarioNote = (scenarioId: string, note: string) => api(notesOf(scenarioId), { method: 'POST', json: { note } });
