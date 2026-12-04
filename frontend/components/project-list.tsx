'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { type Project, listProjects } from '@/lib/api/projects';
import { routes } from '@/lib/routes';

/** A plain way into a workspace, until the Projects page exists (spec 0014, task 5). */
export function ProjectList() {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listProjects().then(setProjects, (reason) => setError(reason.message));
  }, []);

  return (
    <main className="mx-auto max-w-2xl px-4 py-8 text-foreground">
      <h1 className="mb-4 text-2xl font-bold">Choose a project</h1>
      {error && <p role="alert" className="text-red-500">The projects could not be loaded: {error}</p>}
      {!projects && !error && <p>Loading projects...</p>}
      {projects?.length === 0 && <p>No projects yet. Create one in the main app first.</p>}
      <ul className="space-y-2">
        {projects?.map((project) => (
          <li key={project.id}>
            <Link
              href={routes.workspace(project.id)}
              className="block rounded-lg border border-border bg-card p-4 hover:bg-muted"
            >
              <span className="font-medium">{project.name}</span>
              {project.target_url && <span className="block text-sm text-muted-foreground">{project.target_url}</span>}
            </Link>
          </li>
        ))}
      </ul>
    </main>
  );
}
