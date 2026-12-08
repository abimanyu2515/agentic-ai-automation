import { api } from './client';

export interface Project {
  id: string;
  name: string;
  description: string;
  line_of_business: string;
  framework: string;
  created_at: string;
  target_url: string | null;
  /** Script checks may submit forms on the site only when this is on. */
  is_safe_test_environment: boolean;
  /** The project's reference test cases, or null without a golden file (spec 0014, AC-24). */
  golden_dataset: GoldenDataset | null;
  /** Backend runs analyse a failure and try to heal it (spec 0011). */
  self_healing_enabled: boolean;
  /** From the vault. The password is never sent back. */
  target_username?: string | null;
  bug_auto_submit?: boolean;
  /** From 0 to 1. */
  bug_auto_submit_min_confidence?: number;
  a11y_enabled?: boolean;
  a11y_gate_mode?: GateMode;
  a11y_block_severity?: 'serious' | 'critical';
  visual_enabled?: boolean;
  visual_gate_mode?: GateMode;
  /** Percent of pixels, from 0 to 100. */
  visual_threshold_percent?: number;
  visual_mask_selectors?: string[];
}

export type GateMode = 'off' | 'warn' | 'block';

/** The settings a project page changes. A field left out stays as it is. */
export interface ProjectSettings {
  target_url: string;
  target_username: string;
  /** Empty keeps the stored password. */
  target_password: string;
  is_safe_test_environment: boolean;
  bug_auto_submit: boolean;
  bug_auto_submit_min_confidence: number;
  self_healing_enabled: boolean;
  a11y_enabled: boolean;
  a11y_gate_mode: GateMode;
  a11y_block_severity: 'serious' | 'critical';
  visual_enabled: boolean;
  visual_gate_mode: GateMode;
  visual_threshold_percent: number;
  visual_mask_selectors: string[];
}

export interface GoldenDataset {
  filename: string;
  format: 'pdf' | 'csv';
  size: number;
  case_count: number;
  uploaded_at: string;
  /** A user ID, for the audit trail. */
  uploaded_by: string | null;
}

export interface NewProject {
  name: string;
  description: string;
  line_of_business: string;
  target_url: string;
}

export interface Release {
  id: string;
  name: string;
  description: string | null;
  status: string;
}

export type TestCycle = Release;

export interface NewRelease {
  name: string;
  description: string;
  status: string;
}

const at = (projectId: string) => `/api/v1/projects/${encodeURIComponent(projectId)}`;
const cyclesOf = (releaseId: string) => `/api/v1/releases/${encodeURIComponent(releaseId)}/cycles`;

export const listProjects = () => api<Project[]>('/api/v1/projects');
export const getProject = (projectId: string) => api<Project>(at(projectId));
export const createProject = (project: NewProject) =>
  api<Project>('/api/v1/projects', { method: 'POST', json: { ...project, framework: 'playwright' } });
/** Needs `Projects.edit`. */
export const updateProjectSettings = (projectId: string, settings: ProjectSettings) =>
  api<Project>(at(projectId), { method: 'PUT', json: settings });

/** Upload or replace the golden file: a PDF or CSV of at most 10 MB. */
export function uploadGoldenDataset(projectId: string, file: File) {
  const body = new FormData();
  body.append('file', file);
  return api<GoldenDataset>(`${at(projectId)}/golden-dataset`, { method: 'PUT', body });
}

/** Safe to repeat: answers 204 also when there is no golden file. */
export const removeGoldenDataset = (projectId: string) => api<null>(`${at(projectId)}/golden-dataset`, { method: 'DELETE' });

export const listReleases = (projectId: string) => api<Release[]>(`${at(projectId)}/releases`);
export const createRelease = (projectId: string, release: NewRelease) =>
  api<Release>(`${at(projectId)}/releases`, { method: 'POST', json: release });

export const listCycles = (releaseId: string) => api<TestCycle[]>(cyclesOf(releaseId));
export const createCycle = (releaseId: string, cycle: NewRelease) =>
  api<TestCycle>(cyclesOf(releaseId), { method: 'POST', json: cycle });
