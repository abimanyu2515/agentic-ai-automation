import { api } from './client';

export interface Project {
  id: string;
  name: string;
  target_url: string | null;
}

export const listProjects = () => api<Project[]>('/api/v1/projects');
