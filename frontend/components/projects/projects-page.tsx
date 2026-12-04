'use client';

import { useState } from 'react';
import Link from 'next/link';
import { FolderPlusIcon, PlusIcon, SearchIcon, SearchXIcon } from 'lucide-react';
import { LoadError, PageHeader, PageLoading } from '@/components/page';
import { useCan } from '@/components/shell/providers';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { InputGroup, InputGroupAddon, InputGroupInput } from '@/components/ui/input-group';
import { matchesProject } from '@/lib/projects';
import { routes } from '@/lib/routes';
import { useProjects } from '@/lib/use-project';
import { CreateProjectDialog } from './create-project-dialog';

export function ProjectsPage() {
  const projects = useProjects();
  const canCreate = useCan('Projects.create');
  const [search, setSearch] = useState('');
  const [isCreating, setIsCreating] = useState(false);
  const found = projects.data?.filter((project) => matchesProject(project, search)) ?? [];
  const createButton = canCreate && <Button onClick={() => setIsCreating(true)}><PlusIcon data-icon="inline-start" />Create new project</Button>;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Projects" description="Select a project to continue, or create a new one.">
        {Boolean(projects.data?.length) && (
          <InputGroup className="w-64">
            <InputGroupAddon><SearchIcon /></InputGroupAddon>
            <InputGroupInput
              type="search" placeholder="Search projects" aria-label="Search projects"
              value={search} onChange={(event) => setSearch(event.target.value)}
            />
          </InputGroup>
        )}
        {Boolean(projects.data?.length) && createButton}
      </PageHeader>

      {projects.isPending && <PageLoading />}
      {!projects.data && projects.error && <LoadError what="The projects" error={projects.error} onRetry={() => void projects.refetch()} />}
      {projects.data?.length === 0 && (
        <Empty className="border">
          <EmptyHeader>
            <EmptyMedia variant="icon"><FolderPlusIcon /></EmptyMedia>
            <EmptyTitle>No projects yet</EmptyTitle>
            <EmptyDescription>
              {canCreate ? 'Create one for the application you want to test.' : 'Ask a project manager to create one.'}
            </EmptyDescription>
          </EmptyHeader>
          <EmptyContent>{createButton}</EmptyContent>
        </Empty>
      )}
      {Boolean(projects.data?.length) && !found.length && (
        <Empty className="border">
          <EmptyHeader>
            <EmptyMedia variant="icon"><SearchXIcon /></EmptyMedia>
            <EmptyTitle>No project matches “{search}”</EmptyTitle>
            <EmptyDescription>The search looks at the name, the description, and the line of business.</EmptyDescription>
          </EmptyHeader>
        </Empty>
      )}
      <ul className="grid gap-4 sm:grid-cols-2 2xl:grid-cols-3">
        {found.map((project) => (
          <li key={project.id}>
            <Card className="relative h-full transition-colors focus-within:ring-2 focus-within:ring-ring hover:bg-accent">
              <CardHeader>
                <CardTitle>
                  {/* The whole card is the link. */}
                  <h2 className="truncate">
                    <Link href={routes.dashboard(project.id)} className="outline-none after:absolute after:inset-0">{project.name}</Link>
                  </h2>
                </CardTitle>
                <CardDescription className="line-clamp-2">{project.description}</CardDescription>
              </CardHeader>
              <CardContent className="mt-auto flex min-w-0 items-center gap-3">
                <Badge variant="outline" className="capitalize">{project.line_of_business}</Badge>
                <span className="truncate text-muted-foreground">{project.target_url ?? 'No target URL'}</span>
              </CardContent>
            </Card>
          </li>
        ))}
      </ul>
      <CreateProjectDialog open={isCreating} onOpenChange={setIsCreating} />
    </div>
  );
}
