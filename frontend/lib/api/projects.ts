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

export const listReleases = (projectId: string) => api<Release[]>(`${at(projectId)}/releases`);
export const createRelease = (projectId: string, release: NewRelease) =>
  api<Release>(`${at(projectId)}/releases`, { method: 'POST', json: release });

export const listCycles = (releaseId: string) => api<TestCycle[]>(cyclesOf(releaseId));
export const createCycle = (releaseId: string, cycle: NewRelease) =>
  api<TestCycle>(cyclesOf(releaseId), { method: 'POST', json: cycle });
