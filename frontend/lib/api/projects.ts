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
  /** TinyFish, an outside service, may read the project's public pages (spec 0025). */
  site_reader_enabled?: boolean;
  /** The server has a TinyFish key, so the switch can be turned on. */
  site_reader_available?: boolean;
  /** Backend runs analyse a failure and try to heal it (spec 0011). */
  self_healing_enabled: boolean;
  /** The language Selenium scripts are written in (spec 0029). */
  selenium_language?: SeleniumLanguage;
  /** Each test case picks its Selenium language; the project language above is then not used. */
  selenium_language_per_test_case?: boolean;
  /** Prefills the Jira query of the golden import (spec 0023, AC-8). */
  jira_project_key?: string | null;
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

export type SeleniumLanguage = 'python' | 'java' | 'javascript' | 'csharp';

/** The settings a project page changes. A field left out stays as it is. */
export interface ProjectSettings {
  target_url: string;
  target_username: string;
  /** Empty keeps the stored password. */
  target_password: string;
  is_safe_test_environment: boolean;
  site_reader_enabled: boolean;
  bug_auto_submit: boolean;
  bug_auto_submit_min_confidence: number;
  self_healing_enabled: boolean;
  selenium_language: SeleniumLanguage;
  selenium_language_per_test_case: boolean;
  a11y_enabled: boolean;
  a11y_gate_mode: GateMode;
  a11y_block_severity: 'serious' | 'critical';
  visual_enabled: boolean;
  visual_gate_mode: GateMode;
  visual_threshold_percent: number;
  visual_mask_selectors: string[];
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
/** Needs `Projects.delete`. */
export const deleteProject = (projectId: string) => api<{ detail: string }>(at(projectId), { method: 'DELETE' });

export const listReleases = (projectId: string) => api<Release[]>(`${at(projectId)}/releases`);
export const createRelease = (projectId: string, release: NewRelease) =>
  api<Release>(`${at(projectId)}/releases`, { method: 'POST', json: release });

export const listCycles = (releaseId: string) => api<TestCycle[]>(cyclesOf(releaseId));
export const createCycle = (releaseId: string, cycle: NewRelease) =>
  api<TestCycle>(cyclesOf(releaseId), { method: 'POST', json: cycle });
