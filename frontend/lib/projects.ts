import type { Project } from '@/lib/api/projects';

/** The search of the project lists: name, description, and line of business. */
export function matchesProject(project: Pick<Project, 'name' | 'description' | 'line_of_business'>, search: string): boolean {
  const text = search.trim().toLowerCase();
  return [project.name, project.description, project.line_of_business].some((part) => (part ?? '').toLowerCase().includes(text));
}
